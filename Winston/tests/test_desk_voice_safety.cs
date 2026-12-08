using System;
using System.Collections.Generic;

class FakeDeskRecognition : IDeskRecognition
{
    readonly Queue<string> commands;
    readonly Action closed;

    public FakeDeskRecognition(Queue<string> commands, Action closed)
    {
        this.commands = commands;
        this.closed = closed;
    }

    public string Listen()
    {
        return commands.Dequeue();
    }

    public void Dispose()
    {
        closed();
    }
}

class DeskVoiceSafetyTest
{
    static int Main()
    {
        bool microphoneOpen = false;
        int opens = 0;
        int speech = 0;
        var notices = new List<string>();
        var commands = new Queue<string>(new[] {
            "Winston open Today", "Winston what can you do", "Winston go quiet"
        });
        DeskVoice.RunCommands(
            () => {
                if (microphoneOpen) throw new Exception("microphone opened twice");
                microphoneOpen = true;
                opens++;
                return new FakeDeskRecognition(commands, () => microphoneOpen = false);
            },
            text => {
                if (microphoneOpen) throw new Exception("speech overlapped microphone capture");
                speech++;
            },
            notice => notices.Add(notice));
        if (microphoneOpen || opens != 2 || speech != 2 ||
            notices.Count != 2 || notices[0] != "ready" || notices[1] != "today")
            throw new Exception("unexpected desk voice lifecycle");
        try
        {
            DeskVoice.RunCommands(
                () => {
                    microphoneOpen = true;
                    return new FakeDeskRecognition(new Queue<string>(), () => microphoneOpen = false);
                },
                text => {
                    if (microphoneOpen) throw new Exception("speech overlapped microphone capture");
                },
                notice => { });
            throw new Exception("recognition failure was hidden");
        }
        catch (InvalidOperationException)
        {
            if (microphoneOpen) throw new Exception("microphone was not released after recognition failure");
        }
        Console.WriteLine("PASS fallback speech never overlaps synthetic microphone capture");
        return 0;
    }
}
