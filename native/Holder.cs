// Build using the .NET Framework 4.x csc compiler, /target:winexe.
using System;
using System.IO;
using System.IO.Pipes;
using System.Security.Principal;
using System.Text.RegularExpressions;

internal static class Holder
{
    private static int Main(string[] args)
    {
        if (args.Length != 2 || args[0] != "--docklink-holder" ||
            !Regex.IsMatch(args[1], @"\A[0-9a-f]{32}\z"))
            return 2;

        // The bridge owns the other end. Both a graceful stop and a crash
        // close the pipe, ending this process and the Steam shortcut with it.
        try
        {
            using (var pipe = new NamedPipeClientStream(".", "DockLink." + args[1],
                PipeDirection.In, PipeOptions.None, TokenImpersonationLevel.Anonymous))
            {
                pipe.Connect(400);
                pipe.ReadByte();
            }
            return 0;
        }
        catch (TimeoutException) { return 1; } // Started outside DockLink.
        catch (IOException) { return 0; } // The server disconnected.
        catch (UnauthorizedAccessException) { return 1; }
    }
}
