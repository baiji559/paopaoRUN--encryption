using System;
using System.IO;

namespace XbudAuth
{
    internal static class Program
    {
        private static string GetArg(string[] args, string name)
        {
            for (int i = 0; i < args.Length - 1; i++)
            {
                if (string.Equals(args[i], name, StringComparison.OrdinalIgnoreCase))
                {
                    return args[i + 1];
                }
            }
            return "";
        }

        private static int Main(string[] args)
        {
            Console.OutputEncoding = System.Text.Encoding.UTF8;
            if (args.Length == 0)
            {
                Console.WriteLine("{\"error\":\"missing_command\"}");
                return 1;
            }

            string cmd = args[0].ToLowerInvariant();
            string dataDir = GetArg(args, "--data");
            if (string.IsNullOrWhiteSpace(dataDir))
            {
                Console.WriteLine("{\"error\":\"missing_data_dir\"}");
                return 1;
            }

            if (cmd == "status")
            {
                AuthStatus s = AuthCore.GetStatus(dataDir);
                Console.WriteLine(
                    "{\"authorized\":" + (s.Authorized ? "true" : "false")
                    + ",\"expires_utc\":" + s.ExpiresUtc
                    + ",\"remaining_seconds\":" + s.RemainingSeconds
                    + ",\"remaining_days\":" + s.RemainingDays
                    + ",\"reason\":\"" + AuthCore.JsonEscape(s.Reason) + "\"}"
                );
                return 0;
            }

            if (cmd == "verify")
            {
                try
                {
                    string code = GetArg(args, "--code");
                    VerifyResult r = AuthCore.VerifyAndActivate(dataDir, code);
                    Console.WriteLine(
                        "{\"verified\":" + (r.Verified ? "true" : "false")
                        + ",\"expires_utc\":" + r.ExpiresUtc
                        + ",\"remaining_days\":" + r.RemainingDays
                        + ",\"error\":\"" + AuthCore.JsonEscape(r.Error) + "\"}"
                    );
                    return r.Verified ? 0 : 2;
                }
                catch (Exception ex)
                {
                    Console.WriteLine("{\"verified\":false,\"error\":\"" + AuthCore.JsonEscape(ex.GetType().Name + ": " + ex.Message) + "\"}");
                    return 3;
                }
            }

            Console.WriteLine("{\"error\":\"unknown_command\"}");
            return 1;
        }
    }
}
