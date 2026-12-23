using System.Diagnostics;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace Tankei.MuseBle;

public sealed class Peer
{
    private string? owner;
    private bool ended;

    public bool Subscribe(string? id, int count)
    {
        lock (this)
        {
            if (ended || count != 1 || string.IsNullOrEmpty(id) || (owner != null && owner != id))
            {
                ended = true;
                return false;
            }
            owner = id;
            return true;
        }
    }

    public bool CanSend(string id)
    {
        lock (this) return !ended && owner != null && id == owner;
    }
}

public static class Packets
{
    // Phone writes and SDK notifications have different limits.
    public const int MaxWrite = 512;

    public static string Input(int mtu, byte[] packet)
    {
        if (mtu is < 23 or > 517 || packet.Length is < 1 or > MaxWrite || packet.Length > mtu - 3)
            throw new InvalidDataException();
        return $"RX {mtu} {Convert.ToBase64String(packet)}";
    }

    public static byte[] Notification(string line, int limit)
    {
        if (!line.StartsWith("TX ", StringComparison.Ordinal) || line.Length > 219)
            throw new InvalidDataException();
        Span<byte> buffer = stackalloc byte[160];
        if (!Convert.TryFromBase64String(line[3..], buffer, out var count) || count == 0 || count > limit)
            throw new InvalidDataException();
        return buffer[..count].ToArray();
    }
}

public sealed class Bridge : IAsyncDisposable
{
    private readonly Process process;
    private readonly SemaphoreSlim writeLock = new(1);
    private readonly Task drain;

    public Bridge(bool pair)
    {
        var settings = new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, "wsl.exe"))
        {
            UseShellExecute = false, CreateNoWindow = true, RedirectStandardInput = true,
            RedirectStandardOutput = true, RedirectStandardError = true,
            StandardInputEncoding = new UTF8Encoding(false), StandardOutputEncoding = Encoding.UTF8
        };
        foreach (var arg in new[] { "-d", "Ubuntu", "--exec", "/usr/bin/python3", "-I", "-B",
                                    "scripts/muse-ble/muse_bridge.py", pair ? "pair" : "discover" })
            settings.ArgumentList.Add(arg);
        process = Process.Start(settings) ?? throw new IOException();
        process.StandardInput.NewLine = "\n";
        process.StandardInput.AutoFlush = true;
        drain = process.StandardError.BaseStream.CopyToAsync(Stream.Null);
    }

    public async Task<string> ReadAsync(CancellationToken token)
    {
        var line = await process.StandardOutput.ReadLineAsync().WaitAsync(token);
        if (line == null || line.Length > 232) throw new InvalidDataException();
        return line;
    }

    public async Task<string> ReadyAsync(CancellationToken token)
    {
        var line = await ReadAsync(token);
        if (line.StartsWith("DONE ", StringComparison.Ordinal))
            throw new InvalidOperationException(Status(line));
        if (!Regex.IsMatch(line, "^READY MuseGadget[0-9A-F]{6}$")) throw new InvalidDataException();
        return line[6..];
    }

    public static string Status(string line) => line switch
    {
        "DONE INFO" or "DONE NO_INFO" or "DONE PAIRED" or "DONE ALREADY_PAIRED" or
        "DONE WINDOW_CLOSED" or "DONE TOKEN_REQUIRED" or "DONE PRIVATE_STATE_REQUIRED" or
        "DONE INVALID_SDK_TOKEN" => line[5..],
        _ => "SDK_ERROR"
    };

    public async Task WriteAsync(string line, CancellationToken token)
    {
        await writeLock.WaitAsync(token);
        try { await process.StandardInput.WriteLineAsync(line.AsMemory(), token); }
        finally { writeLock.Release(); }
    }

    public async ValueTask DisposeAsync()
    {
        try
        {
            if (!process.HasExited)
            {
                using var close = new CancellationTokenSource(TimeSpan.FromSeconds(1));
                try { await WriteAsync("END", close.Token); }
                catch (Exception e) when (e is IOException or OperationCanceledException) { }
            }
            try { process.StandardInput.Close(); }
            catch (IOException) when (process.HasExited) { }
            if (!process.HasExited)
            {
                using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(3));
                try { await process.WaitForExitAsync(timeout.Token); }
                catch (OperationCanceledException)
                {
                    if (!process.HasExited) process.Kill();
                    await process.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(3));
                }
            }
            // A WSL diagnostic handle can outlive the client. Do not replace the
            // original cancellation result with a timeout draining stderr.
            await Task.WhenAny(drain, Task.Delay(500));
        }
        finally { process.Dispose(); }
    }

    public static async Task CheckPipeAsync(CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        using var window = CancellationTokenSource.CreateLinkedTokenSource(token);
        window.CancelAfter(TimeSpan.FromSeconds(15));
        await using var pipe = new Bridge(false);
        var name = await pipe.ReadyAsync(window.Token);
        var payload = Encoding.UTF8.GetBytes("{\"action\":\"get_device_info\"}");
        await pipe.WriteAsync(Packets.Input(163, payload), window.Token);
        using var assembled = new MemoryStream();
        int total = 1;
        for (int i = 0; i < total; i++)
        {
            var frame = Packets.Notification(await pipe.ReadAsync(window.Token), 160);
            if (frame.Length < 4 || frame[0] != 0xfe || frame[1] != i || frame[2] == 0 ||
                (i != 0 && total != frame[2])) throw new InvalidDataException();
            total = frame[2];
            assembled.Write(frame, 3, frame.Length - 3);
        }
        using var info = JsonDocument.Parse(assembled.ToArray());
        var root = info.RootElement;
        if (root.GetProperty("type").GetString() != "device_info" ||
            root.GetProperty("node_id").GetString() != "gadget-" + name[^6..].ToLowerInvariant())
            throw new InvalidDataException();
        if (await pipe.ReadAsync(window.Token) != "DONE INFO") throw new InvalidDataException();
    }
}
