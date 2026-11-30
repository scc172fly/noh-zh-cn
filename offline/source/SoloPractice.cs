using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;

internal static class SoloPractice
{
    private const string DisplayName = "NoH";
    private const string BaseModName = "noh";
    private const string LanguageModName = "noh-zh-cn";
    private const string ProfileName = LanguageModName + "-offline";
    private const string EngineFileName = "noh-engine.exe";
    private const int PracticePort = 12235;
    private const uint LoadWithAlteredSearchPath = 8;
    private const string ModArguments = "-mod \"" + BaseModName + ";" + LanguageModName + ";" + ProfileName + "\"";

    private static string ProfileDirectory(string root)
    {
        return Path.Combine(PortableFolders.Documents(root), "Juvio", ProfileName);
    }

    private static bool IsRunConfig(string file)
    {
        Guid id;
        return file.Length == 45 && file.StartsWith("noh-solo-", StringComparison.Ordinal)
            && file.EndsWith(".cfg", StringComparison.Ordinal)
            && Guid.TryParseExact(file.Substring(9, 32), "N", out id);
    }

    private static void PublishEngineProcess(string root, string[] args)
    {
        const string exec = "Exec #/";
        int autoexec = Array.IndexOf(args, "-autoexec");
        if (autoexec < 0 || autoexec + 1 >= args.Length || !args[autoexec + 1].StartsWith(exec, StringComparison.Ordinal))
            throw new InvalidOperationException("缺少单机练习启动配置，请从选图窗口启动。");

        string file = args[autoexec + 1].Substring(exec.Length);
        string profile = ProfileDirectory(root);
        if (!IsRunConfig(file) || !File.Exists(Path.Combine(profile, file)))
            throw new FileNotFoundException("单机练习启动配置已失效，请重新选图。");

        using (var process = Process.GetCurrentProcess())
            File.WriteAllText(Path.Combine(profile, Path.ChangeExtension(file, ".pid")), process.Id.ToString(CultureInfo.InvariantCulture));
    }

    [UnmanagedFunctionPointer(CallingConvention.Winapi)]
    private delegate int EngineEntry(IntPtr instance);

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern IntPtr LoadLibraryEx(string path, IntPtr reserved, uint flags);

    [DllImport("kernel32.dll", CharSet = CharSet.Ansi, ExactSpelling = true, SetLastError = true)]
    private static extern IntPtr GetProcAddress(IntPtr module, string name);

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern IntPtr GetModuleHandle(string name);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool SetWindowText(IntPtr window, string text);

    private delegate bool WindowCallback(IntPtr window, IntPtr state);

    [DllImport("user32.dll")]
    private static extern bool EnumWindows(WindowCallback callback, IntPtr state);

    [DllImport("user32.dll")]
    private static extern uint GetWindowThreadProcessId(IntPtr window, out uint processId);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int GetWindowText(IntPtr window, StringBuilder text, int capacity);

    private static void RefreshEngineWindowTitle(object state)
    {
        uint engineProcessId = (uint)state;
        var title = new StringBuilder(64);
        EnumWindows(delegate(IntPtr window, IntPtr unused)
        {
            uint processId;
            GetWindowThreadProcessId(window, out processId);
            if (processId == engineProcessId && GetWindowText(window, title, title.Capacity) > 0
                && title.ToString() == "Heroes of Newerth")
                SetWindowText(window, DisplayName);
            return true;
        }, IntPtr.Zero);
    }

    [STAThread]
    private static int Main(string[] args)
    {
        try
        {
            string executableDirectory = AppDomain.CurrentDomain.BaseDirectory;
            if (args.Length > 0)
            {
                string bin = executableDirectory;
                string gameRoot = Path.GetFullPath(Path.Combine(bin, ".."));
                PublishEngineProcess(gameRoot, args);
                Directory.SetCurrentDirectory(gameRoot);
                IntPtr engine = LoadLibraryEx(Path.Combine(bin, "k2.dll"), IntPtr.Zero, LoadWithAlteredSearchPath);
                if (engine == IntPtr.Zero)
                    throw new Win32Exception();
                PortableFolders.Redirect(engine, gameRoot);
                LoopbackNetwork.Restrict(engine);

                IntPtr address = GetProcAddress(engine, "EntryPoint");
                if (address == IntPtr.Zero)
                    throw new Win32Exception();

                var entry = (EngineEntry)Marshal.GetDelegateForFunctionPointer(address, typeof(EngineEntry));
                using (var process = Process.GetCurrentProcess())
                using (var captionTimer = new System.Threading.Timer(RefreshEngineWindowTitle, (uint)process.Id, 0, 500))
                    return entry(GetModuleHandle(null));
            }

            bool isFirst;
            using (var instance = new Mutex(true, @"Local\noh-offline", out isFirst))
            {
                if (!isFirst)
                {
                    MessageBox.Show("地图选择或单机练习已经打开。退出当前练习后即可更换地图。", DisplayName + " 单机练习");
                    return 0;
                }

                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Application.Run(new MapPicker(executableDirectory));
            }
            return 0;
        }
        catch (Exception error)
        {
            MessageBox.Show(error.Message, DisplayName + " 单机练习", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }

    private sealed class PracticeMap
    {
        internal readonly string Name;
        internal readonly string Id;
        internal readonly int TeamSize;

        internal PracticeMap(string name, string id, int teamSize)
        {
            Name = name;
            Id = id;
            TeamSize = teamSize;
        }

        public override string ToString() { return Name; }
    }

    private sealed class MapPicker : Form
    {
        private readonly string gameRoot;
        private readonly string enginePath;
        private readonly string profile;
        private readonly string logPath;
        private readonly ComboBox maps;
        private readonly Label status;
        private readonly System.Windows.Forms.Timer poll;
        private Process game;
        private string gameConfig;
        private bool readingCurrentLog;
        private long logOffset;
        private string logTail = "";
        private bool connected;
        private DateTime? processEndedAt;

        internal MapPicker(string gameRoot)
        {
            this.gameRoot = gameRoot;
            enginePath = Path.Combine(gameRoot, "bin", EngineFileName);
            profile = ProfileDirectory(gameRoot);
            logPath = Path.Combine(profile, "console.log");

            Text = DisplayName + " 简体中文单机测试版";
            var windowIcon = System.Drawing.Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            Icon = windowIcon;
            ClientSize = new Size(410, 147);
            AutoScaleMode = AutoScaleMode.Dpi;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            Font = new Font("Microsoft YaHei UI", 10);

            var mapLabel = new Label { Text = "练习地图", AutoSize = true, Location = new Point(22, 20) };
            maps = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, Location = new Point(22, 46), Width = 366 };
            maps.Items.AddRange(new object[]
            {
                new PracticeMap("卡迪瓦尔森林（凤凰）", "caldavarphoenix", 5),
                new PracticeMap("中路大战", "midwars", 5),
                new PracticeMap("场地测试", "fieldtest", 5),
                new PracticeMap("决战", "showdown", 1)
            });
            maps.SelectedIndex = 2;
            var start = new Button { Text = "开始练习", Location = new Point(286, 95), Size = new Size(102, 32) };
            status = new Label { Text = "默认英雄为美猴王", Location = new Point(22, 95), Size = new Size(255, 46) };
            start.Click += delegate { StartPractice(); };
            AcceptButton = start;
            Controls.AddRange(new Control[] { mapLabel, maps, start, status });

            poll = new System.Windows.Forms.Timer { Interval = 500 };
            poll.Tick += delegate { CheckPractice(); };
            FormClosed += delegate
            {
                poll.Dispose();
                if (windowIcon != null)
                    windowIcon.Dispose();
            };
        }

        private void StartPractice()
        {
            try
            {
                foreach (string mod in new[] { BaseModName, LanguageModName })
                {
                    if (!File.Exists(Path.Combine(gameRoot, mod, "resources0.jz")))
                        throw new FileNotFoundException("找不到游戏或简体中文资源：" + mod);
                }

                Directory.CreateDirectory(profile);
                string startup = Path.Combine(profile, "startup.cfg");
                if (!File.Exists(startup))
                    File.WriteAllText(startup, "SetSave \"host_locale\" \"zh\"\r\n");

                // This engine build always uses the standard loopback port for practice.
                try
                {
                    using (var socket = new Socket(AddressFamily.InterNetwork, SocketType.Dgram, ProtocolType.Udp))
                    {
                        socket.ExclusiveAddressUse = true;
                        socket.Bind(new IPEndPoint(IPAddress.Loopback, PracticePort));
                    }
                }
                catch (SocketException error)
                {
                    if (error.SocketErrorCode != SocketError.AddressAlreadyInUse && error.SocketErrorCode != SocketError.AccessDenied)
                        throw;
                    status.Text = "本机练习端口已被占用。请先退出正在运行的练习。";
                    return;
                }

                var map = (PracticeMap)maps.SelectedItem;
                gameConfig = "noh-solo-" + Guid.NewGuid().ToString("N") + ".cfg";
                // The autoexec runs after the engine has loaded the game definitions.
                File.WriteAllLines(Path.Combine(profile, gameConfig), new[]
                {
                    "Set practice_team 1",
                    "Set practice_fakeplayers 0",
                    "Set practice_hero Hero_MonkeyKing",
                    string.Format(CultureInfo.InvariantCulture,
                        "StartGame practice OfflineHeroTest \"map:{0} teamsize:{1} mode:normal\"", map.Id, map.TeamSize)
                });

                readingCurrentLog = false;
                logOffset = 0;
                logTail = "";
                connected = false;
                string args = ModArguments + " -autoexec \"Exec #/" + gameConfig + "\"";
                game = Process.Start(new ProcessStartInfo(enginePath, args)
                {
                    WorkingDirectory = gameRoot,
                    UseShellExecute = false
                });
                processEndedAt = null;
                PrunePreviousRuns();
                Hide();
                poll.Start();
            }
            catch (Exception error)
            {
                MessageBox.Show(this, error.Message, Text, MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        }

        private void CheckPractice()
        {
            if (game.HasExited)
            {
                if (AdoptRestartedGame())
                    return;
                if (!processEndedAt.HasValue)
                    processEndedAt = DateTime.UtcNow;
                if (DateTime.UtcNow - processEndedAt.Value >= TimeSpan.FromSeconds(4))
                    ReturnToMaps(connected ? "已退出练习" : "练习未启动，请重试");
                return;
            }

            string latest = ReadNewLogText();
            if (latest.Contains("Client loading world"))
                connected = true;

            if (latest.Contains("Disconnect - UI_VOID_CMD(Disconnect)"))
                StopPractice("已退出练习");
            else if (!connected && latest.Contains("Failed to start server"))
                StopPractice("本机练习启动或连接失败，请重试");
        }

        private bool AdoptRestartedGame()
        {
            Process candidate = null;
            try
            {
                int id;
                string path = Path.Combine(profile, Path.ChangeExtension(gameConfig, ".pid"));
                if (!int.TryParse(File.ReadAllText(path), out id) || id == game.Id)
                    return false;

                candidate = Process.GetProcessById(id);
                if (candidate.HasExited || !string.Equals(candidate.MainModule.FileName, enginePath, StringComparison.OrdinalIgnoreCase))
                    return false;

                game.Dispose();
                game = candidate;
                candidate = null;
                processEndedAt = null;
                readingCurrentLog = false;
                logOffset = 0;
                logTail = "";
                return true;
            }
            catch (IOException) { return false; }
            catch (ArgumentException) { return false; }
            catch (InvalidOperationException) { return false; }
            catch (Win32Exception) { return false; }
            finally
            {
                if (candidate != null)
                    candidate.Dispose();
            }
        }

        private string ReadNewLogText()
        {
            try
            {
                using (var log = new FileStream(logPath, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
                {
                    if (!readingCurrentLog)
                    {
                        // A new log may still have the old write time while the engine holds it open.
                        var header = new byte[8192];
                        int count = log.Read(header, 0, header.Length);
                        if (!Encoding.UTF8.GetString(header, 0, count).Contains(gameConfig))
                            return "";
                        readingCurrentLog = true;
                    }
                    if (log.Length < logOffset)
                        logOffset = 0;
                    log.Position = logOffset;
                    using (var reader = new StreamReader(log, Encoding.UTF8))
                    {
                        var latest = logTail + reader.ReadToEnd();
                        logOffset = log.Position;
                        // Keep enough context to recognise a message split across two writes.
                        logTail = latest.Substring(Math.Max(0, latest.Length - 120));
                        return latest;
                    }
                }
            }
            catch (IOException) { return ""; }
        }

        private void StopPractice(string message)
        {
            if (!game.HasExited && (!game.CloseMainWindow() || !game.WaitForExit(1800)) && !game.HasExited)
                game.Kill();
            ReturnToMaps(message);
        }

        private void ReturnToMaps(string message)
        {
            poll.Stop();
            game.Dispose();
            game = null;
            status.Text = message;
            Show();
            Activate();
            maps.Focus();
        }

        private void PrunePreviousRuns()
        {
            try
            {
                foreach (string old in Directory.EnumerateFiles(profile, "noh-solo-*.*"))
                {
                    string configName = Path.GetFileName(Path.ChangeExtension(old, ".cfg"));
                    string extension = Path.GetExtension(old);
                    if (configName != gameConfig && IsRunConfig(configName) && (extension == ".cfg" || extension == ".pid"))
                        File.Delete(old);
                }
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }
    }
}
