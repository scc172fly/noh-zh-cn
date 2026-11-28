using System;
using System.Net;
using System.Runtime.InteropServices;

internal static class LoopbackNetwork
{
    private const string Winsock = "ws2_32.dll";
    private const int IPv4 = 2;
    private const int IPv6 = 23;

    [UnmanagedFunctionPointer(CallingConvention.Winapi)]
    private delegate int AddressCall(IntPtr socket, IntPtr address, int length);
    [UnmanagedFunctionPointer(CallingConvention.Winapi)]
    private delegate int DatagramCall(IntPtr socket, IntPtr data, int size, int flags, IntPtr address, int length);
    [UnmanagedFunctionPointer(CallingConvention.Winapi)]
    private delegate int ExtendedConnect(IntPtr socket, IntPtr address, int length, IntPtr caller,
        IntPtr callee, IntPtr sendQos, IntPtr receiveQos);
    [UnmanagedFunctionPointer(CallingConvention.Winapi)]
    private delegate int NameLookup(IntPtr node, IntPtr service, IntPtr hints, out IntPtr result);

    private static readonly AddressCall bindCallback = Bind;
    private static readonly AddressCall connectCallback = Connect;
    private static readonly DatagramCall sendCallback = SendTo;
    private static readonly ExtendedConnect wsaConnectCallback = WsaConnect;
    private static readonly NameLookup lookupCallback = Lookup;

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
    private static extern IntPtr GetModuleHandle(string name);
    [DllImport(Winsock, EntryPoint = "bind")]
    private static extern int BindSocket(IntPtr socket, IntPtr address, int length);
    [DllImport(Winsock, EntryPoint = "bind")]
    private static extern int BindSocket(IntPtr socket, [In] byte[] address, int length);
    [DllImport(Winsock, EntryPoint = "connect")]
    private static extern int ConnectSocket(IntPtr socket, IntPtr address, int length);
    [DllImport(Winsock, EntryPoint = "sendto")]
    private static extern int SendDatagram(IntPtr socket, IntPtr data, int size, int flags, IntPtr address, int length);
    [DllImport(Winsock, EntryPoint = "WSAConnect")]
    private static extern int ConnectExtended(IntPtr socket, IntPtr address, int length, IntPtr caller,
        IntPtr callee, IntPtr sendQos, IntPtr receiveQos);
    [DllImport(Winsock, EntryPoint = "getaddrinfo")]
    private static extern int ResolveName(IntPtr node, IntPtr service, IntPtr hints, out IntPtr result);
    [DllImport(Winsock)]
    private static extern void WSASetLastError(int error);

    internal static void Restrict(IntPtr engine)
    {
        if (!Patch(engine, "bind", bindCallback, 2))
            throw new InvalidOperationException("无法将练习服务器限制在本机地址。");
        PatchConnections(engine);
        foreach (string name in new[] { "origami.dll", "protoservices.dll", "libcurl.dll", "fmod.dll", "crypto-57.dll" })
        {
            IntPtr module = GetModuleHandle(name);
            if (module == IntPtr.Zero)
                continue;
            Patch(module, "bind", bindCallback, 2);
            PatchConnections(module);
        }
    }

    private static void PatchConnections(IntPtr module)
    {
        Patch(module, "connect", connectCallback, 4);
        Patch(module, "sendto", sendCallback, 20);
        Patch(module, "WSAConnect", wsaConnectCallback);
        Patch(module, "getaddrinfo", lookupCallback);
    }

    private static bool Patch(IntPtr module, string name, Delegate callback, int ordinal = 0)
    {
        IntPtr slot = NativeImports.Find(module, Winsock, name, ordinal);
        if (slot == IntPtr.Zero)
            return false;
        NativeImports.Replace(slot, callback);
        return true;
    }

    private static int Bind(IntPtr socket, IntPtr address, int length)
    {
        if (address == IntPtr.Zero || length < 2 || IsLoopback(address, length))
            return BindSocket(socket, address, length);

        int family = Marshal.ReadInt16(address);
        if (family == IPv4 && length >= 16)
        {
            byte[] local = new byte[16];
            Marshal.Copy(address, local, 0, 4);
            local[4] = 127;
            local[7] = 1;
            return BindSocket(socket, local, local.Length);
        }
        if (family == IPv6 && length >= 28)
        {
            byte[] local = new byte[28];
            Marshal.Copy(address, local, 0, 8);
            local[23] = 1;
            return BindSocket(socket, local, local.Length);
        }
        return BindSocket(socket, address, length);
    }

    private static bool IsLoopback(IntPtr address, int length)
    {
        if (address == IntPtr.Zero || length < 2)
            return false;
        int family = Marshal.ReadInt16(address);
        if (family == IPv4 && length >= 16)
            return Marshal.ReadByte(address, 4) == 127;
        if (family != IPv6 || length < 28)
            return family == 0; // AF_UNSPEC can disconnect an existing datagram socket.

        for (int i = 8; i < 18; ++i)
            if (Marshal.ReadByte(address, i) != 0)
                return false;
        if (Marshal.ReadByte(address, 18) == 255 && Marshal.ReadByte(address, 19) == 255)
            return Marshal.ReadByte(address, 20) == 127;
        for (int i = 18; i < 23; ++i)
            if (Marshal.ReadByte(address, i) != 0)
                return false;
        return Marshal.ReadByte(address, 23) == 1;
    }

    private static int RejectRemote()
    {
        WSASetLastError(10013);
        return -1;
    }

    private static int Connect(IntPtr socket, IntPtr address, int length)
    {
        return IsLoopback(address, length) ? ConnectSocket(socket, address, length) : RejectRemote();
    }

    private static int WsaConnect(IntPtr socket, IntPtr address, int length, IntPtr caller,
        IntPtr callee, IntPtr sendQos, IntPtr receiveQos)
    {
        return IsLoopback(address, length)
            ? ConnectExtended(socket, address, length, caller, callee, sendQos, receiveQos) : RejectRemote();
    }

    private static int SendTo(IntPtr socket, IntPtr data, int size, int flags, IntPtr address, int length)
    {
        return address == IntPtr.Zero || IsLoopback(address, length)
            ? SendDatagram(socket, data, size, flags, address, length) : RejectRemote();
    }

    private static int Lookup(IntPtr node, IntPtr service, IntPtr hints, out IntPtr result)
    {
        string host = Marshal.PtrToStringAnsi(node);
        IPAddress ip;
        if (host == null || host.Equals("localhost", StringComparison.OrdinalIgnoreCase)
            || (IPAddress.TryParse(host, out ip) && IPAddress.IsLoopback(ip.IsIPv4MappedToIPv6 ? ip.MapToIPv4() : ip)))
            return ResolveName(node, service, hints, out result);
        result = IntPtr.Zero;
        return 11001;
    }
}
