using Tankei.MuseBle;

int seconds = 120;
if (args.Length is < 1 or > 2 || args[0] is not ("--name-check" or "--check" or "--radio-check" or "--discover" or "--pair") ||
    (args.Length == 2 && (args[0] != "--discover" || !int.TryParse(args[1], out seconds) || seconds is < 1 or > 120)))
{
    Console.Error.WriteLine("TANKEI A-09: --name-check | --check | --radio-check | --discover | --pair");
    return 2;
}
var mode = args[0];
var diagnostic = mode is "--check" or "--radio-check";
using var window = new CancellationTokenSource(TimeSpan.FromSeconds(diagnostic ? 35 : 135));
Console.CancelKeyPress += (_, e) => { e.Cancel = true; window.Cancel(); };
try
{
    Console.WriteLine("TANKEI A-09 | Muse BLE lab | " + mode);
    if (diagnostic)
    {
        await Bridge.CheckPipeAsync(window.Token);
        Console.WriteLine("SDK device-info round trip OK");
        if (mode == "--radio-check")
        {
            await Radio.TestRadioAsync(window.Token);
        }
        else
        {
            using var check = await Radio.CreateAsync(true, window.Token);
            Console.WriteLine("Windows GATT ready");
        }
        return 0;
    }
    var prefix = await RadioName.CheckAsync(window.Token);
    Console.WriteLine("Local Bluetooth name check: " + prefix);
    if (prefix is RadioName.Mismatch or RadioName.Unknown)
    {
        Console.Error.WriteLine("Not advertising. Do not rescan or rename the PC. See scripts/muse-ble/README.md.");
        return 4;
    }
    if (mode == "--name-check") return 0;
    await using var pipe = new Bridge(mode == "--pair");
    await pipe.ReadyAsync(window.Token);
    Console.WriteLine("Local prefix only. Phone visibility has not been verified.");
    using var radio = await Radio.CreateAsync(false, window.Token);
    window.CancelAfter(TimeSpan.FromSeconds(seconds));
    Console.WriteLine($"{seconds}s max | Ctrl+C to stop");
    var status = await radio.RunAsync(pipe, window.Token);
    Console.WriteLine(status);
    return status is "INFO" or "PAIRED" ? 0 : 3;
}
catch (OperationCanceledException)
{
    Console.Error.WriteLine(window.IsCancellationRequested
        ? "STOPPED: window closed or cancelled. No automatic retry."
        : "STOPPED: connection ended. No automatic retry.");
    return 3;
}
catch (InvalidOperationException error) when (System.Text.RegularExpressions.Regex.IsMatch(
    error.Message, "^[A-Z_]{3,48}$"))
{
    Console.Error.WriteLine(error.Message);
    return 3;
}
catch (Exception error)
{
    Console.Error.WriteLine($"STOPPED: {error.GetType().Name} (0x{error.HResult:X8})");
    return 3;
}
finally
{
    Console.WriteLine("Bridge closed.");
}
