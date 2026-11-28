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
    private const string ProfileName = "hon-zh-cn-solo-maps";
    private const int PracticePort = 12235;
    private const uint LoadWithAlteredSearchPath = 8;
    private const string ModArguments = "-mod \"heroes of newerth;hon-zh-cn;" + ProfileName + "\"";

    [UnmanagedFunctionPointer(CallingConvention.Winapi)]
    private delegate int EngineEntry(IntPtr instance);

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern IntPtr LoadLibraryEx(string path, IntPtr reserved, uint flags);

    [DllImport("kernel32.dll", CharSet = CharSet.Ansi, ExactSpelling = true, SetLastError = true)]
    private static extern IntPtr GetProcAddress(IntPtr module, string name);

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern IntPtr GetModuleHandle(string name);

    [STAThread]
    private static int Main(string[] args)
    {
        try
        {
            string bin = AppDomain.CurrentDomain.BaseDirectory;
            string gameRoot = Path.GetFullPath(Path.Combine(bin, ".."));
            if (args.Length > 0)
            {
                Directory.SetCurrentDirectory(gameRoot);
                IntPtr engine = LoadLibraryEx(Path.Combine(bin, "k2.dll"), IntPtr.Zero, LoadWithAlteredSearchPath);
                if (engine == IntPtr.Zero)
                    throw new Win32Exception();

                IntPtr address = GetProcAddress(engine, "EntryPoint");
                if (address == IntPtr.Zero)
                    throw new Win32Exception();

                var entry = (EngineEntry)Marshal.GetDelegateForFunctionPointer(address, typeof(EngineEntry));
                return entry(GetModuleHandle(null));
            }

            bool isFirst;
            using (var instance = new Mutex(true, @"Local\HoNRebornSoloMaps", out isFirst))
            {
                if (!isFirst)
                {
                    MessageBox.Show("地图选择或单机练习已经打开。退出当前练习后即可更换地图。", "HoN 单机练习");
                    return 0;
                }

                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Application.Run(new MapPicker(gameRoot));
            }
            return 0;
        }
        catch (Exception error)
        {
            MessageBox.Show(error.Message, "HoN 单机练习", MessageBoxButtons.OK, MessageBoxIcon.Error);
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

        internal MapPicker(string gameRoot)
        {
            this.gameRoot = gameRoot;
            profile = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments), "Juvio", ProfileName);
            logPath = Path.Combine(profile, "console.log");

            Text = "HoN 简体中文单机练习";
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
            status = new Label { Text = "默认英雄为齐天大圣", Location = new Point(22, 95), Size = new Size(255, 46) };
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
                foreach (string mod in new[] { "heroes of newerth", "hon-zh-cn" })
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
                gameConfig = "hon-solo-" + Guid.NewGuid().ToString("N") + ".cfg";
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
                game = Process.Start(new ProcessStartInfo(Application.ExecutablePath, args)
                {
                    WorkingDirectory = gameRoot,
                    UseShellExecute = false
                });
                Hide();
                poll.Start();
            }
            catch (Exception error)
            {
                ClearGameConfig();
                MessageBox.Show(this, error.Message, Text, MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        }

        private void CheckPractice()
        {
            if (game.HasExited)
            {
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
            ClearGameConfig();
            status.Text = message;
            Show();
            Activate();
            maps.Focus();
        }

        private void ClearGameConfig()
        {
            if (gameConfig == null)
                return;

            try { File.Delete(Path.Combine(profile, gameConfig)); }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
            gameConfig = null;
        }
    }
}
