using System;
using System.ComponentModel;
using System.Runtime.InteropServices;

internal static class NativeImports
{
    [DllImport("kernel32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool VirtualProtect(IntPtr address, UIntPtr size, uint access, out uint previousAccess);

    internal static IntPtr Find(IntPtr module, string libraryName, string functionName, int ordinal = 0)
    {
        int pe = Marshal.ReadInt32(module, 0x3c);
        if (Marshal.ReadInt32(module, pe) != 0x4550 || Marshal.ReadInt16(module, pe + 24) != 0x20b)
            throw new InvalidOperationException("无法识别游戏引擎的文件格式。");

        int imports = Marshal.ReadInt32(module, pe + 24 + 120);
        for (int descriptor = imports; imports != 0 && Marshal.ReadInt32(module, descriptor + 12) != 0; descriptor += 20)
        {
            string library = Marshal.PtrToStringAnsi(IntPtr.Add(module, Marshal.ReadInt32(module, descriptor + 12)));
            if (!string.Equals(library, libraryName, StringComparison.OrdinalIgnoreCase))
                continue;

            int names = Marshal.ReadInt32(module, descriptor);
            int addresses = Marshal.ReadInt32(module, descriptor + 16);
            if (names == 0 || addresses == 0)
                break;

            for (int offset = 0; ; offset += 8)
            {
                long name = Marshal.ReadInt64(module, names + offset);
                if (name == 0)
                    break;
                bool matches = name < 0
                    ? ordinal != 0 && (name & 0xffff) == ordinal
                    : Marshal.PtrToStringAnsi(IntPtr.Add(module, checked((int)name + 2))) == functionName;
                if (matches)
                    return IntPtr.Add(module, addresses + offset);
            }
        }
        return IntPtr.Zero;
    }

    internal static void Replace(IntPtr slot, Delegate callback)
    {
        uint previous;
        if (!VirtualProtect(slot, (UIntPtr)IntPtr.Size, 0x04, out previous))
            throw new Win32Exception();
        try { Marshal.WriteIntPtr(slot, Marshal.GetFunctionPointerForDelegate(callback)); }
        finally
        {
            uint ignored;
            VirtualProtect(slot, (UIntPtr)IntPtr.Size, previous, out ignored);
        }
    }
}
