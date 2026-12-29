// A stand-in for Winston.exe, for switch_test.ps1 only: a watchdog and a page, nothing else.
using System; using System.Diagnostics; using System.IO; using System.Net; using System.Net.Sockets; using System.Text; using System.Threading;
class StandIn {
    static int Main(string[] args) {
        string me = Process.GetCurrentProcess().MainModule.FileName, here = Path.GetDirectoryName(me);
        string local = Path.GetFullPath(Path.Combine(here, @"..\..\..\.."));          // Local\Winston\Releases\Main-x\Winston
        string data = Path.Combine(local, @"Winston\Companion");
        if (Array.IndexOf(args, "--watchdog") >= 0) {
            while (true) {
                var child = Process.Start(new ProcessStartInfo(me, "--background") { UseShellExecute = false, CreateNoWindow = true });
                child.WaitForExit();
                if (child.ExitCode == 0) return 0;
                Thread.Sleep(1000);
            }
        }
        if (File.Exists(Path.Combine(here, "broken"))) return 1;
        var server = new TcpListener(IPAddress.Loopback, 0); server.Start();
        int port = ((IPEndPoint)server.LocalEndpoint).Port;
        File.WriteAllText(Path.Combine(data, "instance.json"), "{\"pid\":" + Process.GetCurrentProcess().Id + ",\"port\":" + port + ",\"token\":\"t\"}");
        string go = Path.Combine(data, "go");
        new Thread(() => { while (true) { Thread.Sleep(300); if (File.Exists(go)) { string words = File.ReadAllText(go); File.Delete(go);
            var start = new ProcessStartInfo("powershell.exe", "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File \"" + Path.Combine(local, @"Winston\Incoming\pc_release.ps1") + "\" " + words) { UseShellExecute = false, CreateNoWindow = true };
            start.EnvironmentVariables["LOCALAPPDATA"] = local; Process.Start(start); } } }) { IsBackground = true }.Start();
        while (true) using (var client = server.AcceptTcpClient()) {
            var stream = client.GetStream(); var buffer = new byte[8192]; int n = stream.Read(buffer, 0, buffer.Length);
            string asked = Encoding.ASCII.GetString(buffer, 0, n); var answer = Encoding.ASCII.GetBytes("HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok");
            stream.Write(answer, 0, answer.Length); stream.Flush();
            if (asked.StartsWith("POST /api/quit") && !File.Exists(Path.Combine(here, "stubborn"))) { client.Close(); Thread.Sleep(200); return 0; }
        }
    }
}
