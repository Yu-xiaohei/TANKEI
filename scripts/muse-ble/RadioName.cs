using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;
using Windows.Devices.Bluetooth;

namespace Tankei.MuseBle;

// The SDK's label is not a WinRT advertisement property. Check the default
// radio, not the PC name or a nearby device; never print its name or address.
public static class RadioName
{
    public const string Standard = "MUSE_PREFIX";
    public const string Experimental = "COMMUNITY_MG_PREFIX";
    public const string Mismatch = "NAME_MISMATCH";
    public const string Unknown = "NAME_UNKNOWN";

    public static string Classify(string? localName)
    {
        if (string.IsNullOrWhiteSpace(localName)) return Unknown;
        if (localName.StartsWith("MuseGadget", StringComparison.OrdinalIgnoreCase)) return Standard;
        if (localName.StartsWith("MG-", StringComparison.OrdinalIgnoreCase)) return Experimental;
        return Mismatch;
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct RadioInfo
    {
        public uint Size;
        public ulong Address;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 248)]
        public string Name;
        public uint ClassOfDevice;
        public ushort Subversion, Manufacturer;
    }

    [DllImport("bthprops.cpl", ExactSpelling = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    private static extern IntPtr BluetoothFindFirstRadio(ref uint parameters, out SafeFileHandle handle);

    [DllImport("bthprops.cpl", ExactSpelling = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    private static extern bool BluetoothFindNextRadio(IntPtr enumeration, out SafeFileHandle handle);

    [DllImport("bthprops.cpl", ExactSpelling = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    private static extern bool BluetoothFindRadioClose(IntPtr enumeration);

    [DllImport("bthprops.cpl", ExactSpelling = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    private static extern uint BluetoothGetRadioInfo(SafeFileHandle handle, ref RadioInfo info);

    public static async Task<string> CheckAsync(CancellationToken token)
    {
        var adapter = await BluetoothAdapter.GetDefaultAsync().AsTask(token);
        if (adapter == null) return Unknown;
        uint size = sizeof(uint);
        var find = BluetoothFindFirstRadio(ref size, out var handle);
        if (find == IntPtr.Zero) return Unknown;
        try
        {
            do
            {
                using (handle)
                {
                    var info = new RadioInfo { Size = (uint)Marshal.SizeOf<RadioInfo>() };
                    if (BluetoothGetRadioInfo(handle, ref info) == 0 && info.Address == adapter.BluetoothAddress)
                        return Classify(info.Name);
                }
            } while (BluetoothFindNextRadio(find, out handle));
            return Unknown;
        }
        finally { BluetoothFindRadioClose(find); }
    }
}
