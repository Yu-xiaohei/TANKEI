using Windows.Devices.Bluetooth;
using Windows.Devices.Bluetooth.GenericAttributeProfile;
using Windows.Security.Cryptography;
using Ad = Windows.Devices.Bluetooth.GenericAttributeProfile.GattServiceProviderAdvertisementStatus;
using Props = Windows.Devices.Bluetooth.GenericAttributeProfile.GattCharacteristicProperties;

namespace Tankei.MuseBle;

public sealed class Advertisement
{
    private readonly TaskCompletionSource<Ad> started = new(TaskCreationOptions.RunContinuationsAsynchronously);
    private readonly TaskCompletionSource<Ad> stopped = new(TaskCreationOptions.RunContinuationsAsynchronously);
    public Task<Ad> Started => started.Task;
    public Task<Ad> Stopped => stopped.Task;

    public void Update(Ad status, BluetoothError error)
    {
        lock (started)
        {
            if (Stopped.IsCompleted) return;
            // This adapter reports Aborted/Success just before Started. Only
            // tolerate it inside the bounded startup window, never once live.
            if (status == Ad.Aborted && error == BluetoothError.Success && !Started.IsCompleted) return;
            if (error != BluetoothError.Success || status is Ad.Stopped or Ad.Aborted)
            {
                started.TrySetException(new IOException());
                stopped.TrySetResult(status);
            }
            else if (status is Ad.Started or Ad.StartedWithoutAllAdvertisementData)
                started.TrySetResult(status);
        }
    }
}

internal sealed class Radio : IDisposable
{
    // Public GATT identifiers from Meta's Linux Device SDK, ble_server.py (dfff3ea5).
    private static readonly Guid ServiceId = new("7fdd3d1c-38ea-46cf-8b46-314ecf5f240c");
    private static readonly Guid RxId = new("4d593029-28a2-4a6e-a1f0-3c2d5e8f9b01");
    private static readonly Guid TxId = new("d75dc4ca-7b2b-4e9c-8f0a-1d2e3f4a5b6c");
    private readonly GattServiceProvider provider;
    private readonly GattLocalCharacteristic rx, tx;
    private readonly Peer peer = new();
    private readonly SemaphoreSlim writes = new(1);
    private readonly CancellationTokenSource ended = new();
    private Bridge? pipe;
    private volatile byte[] last = [];
    private int packets;

    private Radio(GattServiceProvider provider, GattLocalCharacteristic rx, GattLocalCharacteristic tx)
    {
        this.provider = provider;
        this.rx = rx;
        this.tx = tx;
        rx.WriteRequested += Write;
        tx.ReadRequested += Read;
        tx.SubscribedClientsChanged += Subscribers;
    }

    private static async Task<GattServiceProvider> CreateProviderAsync(bool diagnostic, CancellationToken token)
    {
        var adapter = await BluetoothAdapter.GetDefaultAsync().AsTask(token);
        if (adapter is not { IsLowEnergySupported: true, IsPeripheralRoleSupported: true })
            throw new InvalidOperationException("NO_BLE_PERIPHERAL");
        var result = await GattServiceProvider.CreateAsync(diagnostic ? Guid.NewGuid() : ServiceId).AsTask(token);
        if (result.Error != BluetoothError.Success)
            throw new InvalidOperationException("GATT_" + result.Error);
        return result.ServiceProvider;
    }

    public static async Task<Radio> CreateAsync(bool diagnostic, CancellationToken token)
    {
        var provider = await CreateProviderAsync(diagnostic, token);
        async Task<GattLocalCharacteristic> Add(Guid id, Props props)
        {
            var options = new GattLocalCharacteristicParameters
            {
                CharacteristicProperties = props,
                ReadProtectionLevel = GattProtectionLevel.Plain,
                WriteProtectionLevel = GattProtectionLevel.Plain
            };
            var characteristic = await provider.Service.CreateCharacteristicAsync(id, options).AsTask(token);
            if (characteristic.Error != BluetoothError.Success)
                throw new InvalidOperationException("CHARACTERISTIC_" + characteristic.Error);
            return characteristic.Characteristic;
        }
        return new Radio(provider, await Add(RxId, Props.Write | Props.WriteWithoutResponse),
                         await Add(TxId, Props.Read | Props.Notify));
    }

    private void Subscribers(GattLocalCharacteristic sender, object args)
    {
        try
        {
            var clients = sender.SubscribedClients;
            if (!peer.Subscribe(clients.Count == 1 ? clients[0].Session.DeviceId.Id : null, clients.Count))
                ended.Cancel();
            else Console.WriteLine("SUBSCRIBED");
        }
        catch { ended.Cancel(); }
    }

    private async void Write(GattLocalCharacteristic sender, GattWriteRequestedEventArgs args)
    {
        var deferral = args.GetDeferral();
        try
        {
            await writes.WaitAsync(ended.Token);
            try
            {
                var request = await args.GetRequestAsync().AsTask(ended.Token);
                if (request == null) return;
                bool respond = request.Option == GattWriteOption.WriteWithResponse;
                if (pipe == null || !peer.CanSend(args.Session.DeviceId.Id) || request.Offset != 0 ||
                    request.Value.Length is < 1 or > Packets.MaxWrite || ++packets > 2048)
                {
                    if (respond) request.RespondWithProtocolError(GattProtocolError.WriteNotPermitted);
                    ended.Cancel();
                    return;
                }
                CryptographicBuffer.CopyToByteArray(request.Value, out var packet);
                await pipe.WriteAsync(Packets.Input(args.Session.MaxPduSize, packet), ended.Token);
                if (respond) request.Respond();
            }
            finally { writes.Release(); }
        }
        catch { ended.Cancel(); }
        finally { deferral.Complete(); }
    }

    private async void Read(GattLocalCharacteristic sender, GattReadRequestedEventArgs args)
    {
        var deferral = args.GetDeferral();
        try
        {
            var request = await args.GetRequestAsync().AsTask(ended.Token);
            if (request == null) return;
            var packet = last;
            if (!peer.CanSend(args.Session.DeviceId.Id))
                request.RespondWithProtocolError(GattProtocolError.ReadNotPermitted);
            else if (request.Offset > packet.Length)
                request.RespondWithProtocolError(GattProtocolError.InvalidOffset);
            else
            {
                var part = packet.Skip((int)request.Offset).Take((int)request.Length).ToArray();
                request.RespondWithValue(CryptographicBuffer.CreateFromByteArray(part));
            }
        }
        catch { ended.Cancel(); }
        finally { deferral.Complete(); }
    }

    private static async Task<string> AdvertiseAsync(GattServiceProvider service, CancellationToken token,
                                                    Func<CancellationToken, Task<string>> action)
    {
        using var lifetime = CancellationTokenSource.CreateLinkedTokenSource(token);
        var state = new Advertisement();
        void Changed(GattServiceProvider sender, GattServiceProviderAdvertisementStatusChangedEventArgs args)
        {
            state.Update(args.Status, args.Error);
            if (state.Stopped.IsCompleted)
            {
                try { lifetime.Cancel(); }
                catch (ObjectDisposedException) { } // Late OS callback after shutdown.
            }
        }
        service.AdvertisementStatusChanged += Changed;
        try
        {
            service.StartAdvertising(new GattServiceProviderAdvertisingParameters
            {
                IsDiscoverable = true, IsConnectable = true
            });
            var status = await state.Started.WaitAsync(TimeSpan.FromSeconds(10), token);
            lifetime.Token.ThrowIfCancellationRequested();
            Console.WriteLine($"BLE {status}");
            return await action(lifetime.Token);
        }
        finally
        {
            try
            {
                service.StopAdvertising();
                var finish = await Task.WhenAny(state.Stopped, Task.Delay(TimeSpan.FromSeconds(3)));
                Console.WriteLine(finish == state.Stopped ? $"BLE {await state.Stopped}" :
                                  $"BLE stop requested; status={service.AdvertisementStatus}");
            }
            finally { service.AdvertisementStatusChanged -= Changed; }
        }
    }

    public static async Task TestRadioAsync(CancellationToken token)
    {
        // Windows needs a connectable GATT advertisement. Expose no characteristics.
        var empty = await CreateProviderAsync(true, token);
        await AdvertiseAsync(empty, token, async active =>
        {
            await Task.Delay(TimeSpan.FromSeconds(2), active);
            return "RADIO_CHECK";
        });
    }

    public async Task<string> RunAsync(Bridge bridge, CancellationToken token)
    {
        pipe = bridge;
        using var stop = CancellationTokenSource.CreateLinkedTokenSource(ended.Token, token);
        return await AdvertiseAsync(provider, stop.Token, active => RelayAsync(bridge, active));
    }

    private async Task<string> RelayAsync(Bridge bridge, CancellationToken active)
    {
        while (true)
        {
            var line = await bridge.ReadAsync(active);
            if (line.StartsWith("DONE ", StringComparison.Ordinal)) return Bridge.Status(line);
            var client = tx.SubscribedClients.Single();
            if (!peer.CanSend(client.Session.DeviceId.Id)) throw new InvalidDataException();
            var packet = Packets.Notification(line, client.MaxNotificationSize);
            var buffer = CryptographicBuffer.CreateFromByteArray(packet);
            var result = await tx.NotifyValueAsync(buffer, client).AsTask(active);
            if (result.Status != GattCommunicationStatus.Success) throw new IOException();
            last = packet;
        }
    }

    public void Dispose()
    {
        ended.Cancel();
        tx.SubscribedClientsChanged -= Subscribers;
        tx.ReadRequested -= Read;
        rx.WriteRequested -= Write;
        last = [];
        pipe = null;
    }
}
