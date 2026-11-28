using System;
using System.IO;
using System.Runtime.InteropServices;

internal static class PortableFolders
{
    [UnmanagedFunctionPointer(CallingConvention.Winapi)]
    private delegate int ShellFolder(IntPtr window, int folderId, IntPtr token, uint flags, IntPtr path);

    private static ShellFolder nativeFolder;
    private static readonly ShellFolder portableFolder = GetFolder;
    private static string documents;
    private static string roaming;
    private static string local;

    internal static string Documents(string root) { return Path.Combine(root, "data", "Documents"); }

    internal static void Redirect(IntPtr engine, string root)
    {
        documents = Documents(root);
        roaming = Path.Combine(root, "data", "AppData", "Roaming");
        local = Path.Combine(root, "data", "AppData", "Local");
        foreach (string folder in new[] { documents, roaming, local })
        {
            if (folder.Length >= 220)
                throw new IOException("单机测试目录的路径太长，请移动到更短的路径后重试。");
            Directory.CreateDirectory(folder);
        }

        IntPtr slot = NativeImports.Find(engine, "shell32.dll", "SHGetFolderPathW");
        if (slot == IntPtr.Zero)
            throw new InvalidOperationException("当前引擎未找到便携存档所需的目录接口。");
        nativeFolder = (ShellFolder)Marshal.GetDelegateForFunctionPointer(Marshal.ReadIntPtr(slot), typeof(ShellFolder));
        NativeImports.Replace(slot, portableFolder);
    }

    private static int GetFolder(IntPtr window, int folderId, IntPtr token, uint flags, IntPtr path)
    {
        string target;
        switch (folderId & 0xff)
        {
            case 5: target = documents; break;
            case 26: target = roaming; break;
            case 28: target = local; break;
            default: return nativeFolder(window, folderId, token, flags, path);
        }
        char[] characters = (target + '\0').ToCharArray();
        Marshal.Copy(characters, 0, path, characters.Length);
        return 0;
    }
}
