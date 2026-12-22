using System;
using System.Linq;
using System.Speech.Recognition;
using System.Speech.Synthesis;
using System.Threading;

interface IDeskRecognition : IDisposable
{
    string Listen();
}

class DeskRecognition : IDeskRecognition
{
    readonly SpeechRecognitionEngine listener;

    public DeskRecognition()
    {
        var english = SpeechRecognitionEngine.InstalledRecognizers()
            .First(r => r.Culture.TwoLetterISOLanguageName == "en");
        listener = new SpeechRecognitionEngine(english);
        try
        {
            var builder = new GrammarBuilder { Culture = english.Culture };
            builder.Append(new Choices("Winston open Today", "Winston what can you do", "Winston go quiet", "Winston be quiet",
                "Winston you can talk", "Winston stop", "Winston look at this", "Winston record this meeting"));
            listener.LoadGrammar(new Grammar(builder));
            listener.SetInputToDefaultAudioDevice();
        }
        catch
        {
            listener.Dispose();
            throw;
        }
    }

    public string Listen()
    {
        var heard = listener.Recognize(TimeSpan.FromSeconds(3));
        return heard == null || heard.Confidence < 0.72f ? null : heard.Text;
    }

    public void Dispose()
    {
        listener.Dispose();
    }
}

class DeskVoice
{
    // While he is on a call or asked for quiet, nothing is said aloud. The worker switches this.
    static volatile bool quiet;

    static int Main(string[] args)
    {
        try
        {
            using (var speaker = new SpeechSynthesizer())
            {
                var english = speaker.GetInstalledVoices().FirstOrDefault(v => v.Enabled &&
                    v.VoiceInfo.Culture.Name == "en-GB" && v.VoiceInfo.Gender == VoiceGender.Male);
                if (english != null) speaker.SelectVoice(english.VoiceInfo.Name);
                var interrupts = new Thread(() => {
                    string line;
                    while ((line = Console.ReadLine()) != null)
                    {
                        if (line == "quiet") quiet = true;
                        else if (line == "speak") quiet = false;
                        if (line == "interrupt" || line == "quiet") speaker.SpeakAsyncCancelAll();
                    }
                    // Windows closes the worker's pipe even after a crash. Release the mic immediately.
                    Environment.Exit(0);
                });
                interrupts.IsBackground = true;
                interrupts.Start();
                Thread.Sleep(150);      // the worker's first line says whether to be quiet
                if (args.Length == 1 && args[0] == "welcome")
                    Say(speaker, "Hello, Craige. Open Winston and finish Welcome to enable the desk voice commands.");
                else if (args.Length == 1 && args[0] == "pinned")
                    Say(speaker, "Local desk commands use the Windows default microphone. You can choose Follow default in Settings.");
                else if (args.Length == 1 && args[0] == "commands")
                    Listen(speaker);
                else return 2;
            }
            return 0;
        }
        catch (Exception)
        {
            Console.WriteLine("unavailable");
            return 1;
        }
    }

    static void Say(SpeechSynthesizer speaker, string text)
    {
        if (quiet) return;
        using (var finished = new ManualResetEventSlim())
        {
            EventHandler<SpeakCompletedEventArgs> done = (sender, e) => finished.Set();
            speaker.SpeakCompleted += done;
            try { speaker.SpeakAsync(text); finished.Wait(); }
            finally { speaker.SpeakCompleted -= done; }
        }
    }

    static void Listen(SpeechSynthesizer speaker)
    {
        RunCommands(() => new DeskRecognition(), text => Say(speaker, text), Console.WriteLine);
    }

    internal static void RunCommands(Func<IDeskRecognition> open, Action<string> say, Action<string> report)
    {
        say("I'll try the local desk commands. Say Winston open Today, or tap again for quiet.");
        bool ready = false;
        while (true)
        {
            bool help = false;
            using (var listener = open())
            {
                if (!ready)
                {
                    report("ready");
                    ready = true;
                }
                while (!help)
                {
                    switch (listener.Listen())
                    {
                        case "Winston open Today": report("today"); break;
                        case "Winston what can you do": help = true; break;
                        case "Winston go quiet": return;
                        case "Winston be quiet": report("do quiet"); break;
                        case "Winston you can talk": report("do talk"); break;
                        case "Winston stop": report("do stop"); break;
                        case "Winston look at this": report("do look"); break;
                        case "Winston record this meeting": report("do meeting"); break;
                    }
                }
            }
            say("Say Winston, then open Today, look at this, stop, be quiet, you can talk, or record this meeting.");
        }
    }
}
