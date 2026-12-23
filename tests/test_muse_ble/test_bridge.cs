using Tankei.MuseBle;
using Windows.Devices.Bluetooth;
using Ad = Windows.Devices.Bluetooth.GenericAttributeProfile.GattServiceProviderAdvertisementStatus;

static void Check(bool ok)
{
    if (!ok) throw new Exception("Unexpected bridge result");
}

static void Reject(Action action)
{
    try { action(); }
    catch (InvalidDataException) { return; }
    throw new Exception("Invalid frame accepted");
}

Check(RadioName.Classify("MuseGadget12ABCD") == RadioName.Standard);
Check(RadioName.Classify("musegadget-12abcd") == RadioName.Standard);
Check(RadioName.Classify("MuseGadget LAB") == RadioName.Standard);
Check(RadioName.Classify("MG-TANKEI") == RadioName.Experimental);
Check(RadioName.Classify("LAB-MuseGadget") == RadioName.Mismatch);
Check(RadioName.Classify("ordinary-pc") == RadioName.Mismatch);
Check(RadioName.Classify(null) == RadioName.Unknown);
Check(RadioName.Classify(" ") == RadioName.Unknown);
Console.WriteLine("PASS local radio name classification (not an over-the-air observation)");

var peer = new Peer();
Check(!peer.CanSend("phone"));
Check(peer.Subscribe("phone", 1));
Check(peer.CanSend("phone"));
Check(!peer.CanSend("other"));
Check(!peer.Subscribe("other", 1));
Check(!peer.CanSend("phone"));
Check(!peer.Subscribe("phone", 1));
Check(!new Peer().Subscribe("phone", 2));
Check(!new Peer().Subscribe("", 1));
var disconnected = new Peer();
Check(disconnected.Subscribe("phone", 1));
Check(!disconnected.Subscribe(null, 0));
Check(!disconnected.CanSend("phone"));
Console.WriteLine("PASS single peer, disconnect, second subscriber");

Check(Packets.Input(23, [1, 2, 3]) == "RX 23 AQID");
Check(Packets.Notification("TX AQID", 20).SequenceEqual(new byte[] { 1, 2, 3 }));
Check(Packets.Notification("TX " + Convert.ToBase64String(new byte[160]), 512).Length == 160);
Reject(() => Packets.Input(22, [1]));
Reject(() => Packets.Input(518, [1]));
Reject(() => Packets.Input(23, new byte[21]));
foreach (var size in new[] { 161, 177, 241, 253, 512 })
{
    var data = new byte[size];
    Check(Packets.Input(517, data) == "RX 517 " + Convert.ToBase64String(data));
}
Reject(() => Packets.Input(517, new byte[513]));
Reject(() => Packets.Input(256, new byte[254]));
Reject(() => Packets.Notification("TX " + Convert.ToBase64String(new byte[161]), 512));
Reject(() => Packets.Notification("TX " + Convert.ToBase64String(new byte[21]), 20));
Reject(() => Packets.Notification("TX /wA!", 20));
Reject(() => Packets.Notification("TX ", 20));
Reject(() => Packets.Notification("RX 23 AQID", 20));
Console.WriteLine("PASS frame bounds, MTU and direction");

var startup = new Advertisement();
startup.Update(Ad.Aborted, BluetoothError.Success);
Check(!startup.Started.IsCompleted && !startup.Stopped.IsCompleted);
startup.Update(Ad.Started, BluetoothError.Success);
Check(await startup.Started == Ad.Started && !startup.Stopped.IsCompleted);
startup.Update(Ad.Aborted, BluetoothError.Success);
Check(await startup.Stopped == Ad.Aborted);
var rejected = new Advertisement();
rejected.Update(Ad.Aborted, BluetoothError.RadioNotAvailable);
Check(rejected.Started.IsFaulted && rejected.Stopped.IsCompleted);
_ = rejected.Started.Exception;
var normal = new Advertisement();
normal.Update(Ad.StartedWithoutAllAdvertisementData, BluetoothError.Success);
normal.Update(Ad.Stopped, BluetoothError.Success);
Check(await normal.Started == Ad.StartedWithoutAllAdvertisementData && await normal.Stopped == Ad.Stopped);
Console.WriteLine("PASS transient pre-start event, real failure and shutdown");

using var cancelled = new CancellationTokenSource();
cancelled.Cancel();
try
{
    await Bridge.CheckPipeAsync(cancelled.Token);
    throw new Exception("Cancellation was not honored");
}
catch (OperationCanceledException) { }
Console.WriteLine("PASS cancellation before startup");
await Bridge.CheckPipeAsync(CancellationToken.None);
Console.WriteLine("PASS Windows / WSL / SDK device-info round trip");

await using (var idle = new Bridge(false))
{
    using var setup = new CancellationTokenSource(TimeSpan.FromSeconds(15));
    await idle.ReadyAsync(setup.Token);
    using var timeout = new CancellationTokenSource(TimeSpan.FromMilliseconds(150));
    try
    {
        await idle.ReadAsync(timeout.Token).WaitAsync(TimeSpan.FromSeconds(2));
        throw new Exception("Idle read returned without a frame");
    }
    catch (OperationCanceledException) when (timeout.IsCancellationRequested) { }
}
Console.WriteLine("PASS idle read cancellation and WSL shutdown");
