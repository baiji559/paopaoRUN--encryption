using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using Microsoft.Win32;

namespace XbudAuth
{
    public sealed class AuthStatus
    {
        public bool Authorized;
        public long ExpiresUtc;
        public long RemainingSeconds;
        public int RemainingDays;
        public string Reason = "";
    }

    public sealed class VerifyResult
    {
        public bool Verified;
        public long ExpiresUtc;
        public int RemainingDays;
        public string Error = "";
    }

    public static class AuthCore
    {
        public const long LeaseSeconds = 31L * 86400L;
        private static readonly byte[] Entropy = Encoding.UTF8.GetBytes("XbudCampusRunner-v1.3.1-DPAPI-AuthState");
        private static readonly DateTime UnixEpoch = new DateTime(1970, 1, 1, 0, 0, 0, DateTimeKind.Utc);

        public static long NowUtc()
        {
            return (long)(DateTime.UtcNow - UnixEpoch).TotalSeconds;
        }

        public static string ComputeTotp(long stepCounter)
        {
            byte[] msg = new byte[8];
            ulong c = (ulong)stepCounter;
            for (int i = 7; i >= 0; i--)
            {
                msg[i] = (byte)(c & 0xFF);
                c >>= 8;
            }
            byte[] hash;
            using (var hmac = new HMACSHA1(AuthSecret.Key))
            {
                hash = hmac.ComputeHash(msg);
            }
            int offset = hash[hash.Length - 1] & 0x0F;
            int binary = ((hash[offset] & 0x7F) << 24)
                       | ((hash[offset + 1] & 0xFF) << 16)
                       | ((hash[offset + 2] & 0xFF) << 8)
                       | (hash[offset + 3] & 0xFF);
            int otp = binary % 1000000;
            return otp.ToString("D6");
        }

        private static bool ConstantTimeEquals(string a, string b)
        {
            if (a == null || b == null || a.Length != b.Length) return false;
            int diff = 0;
            for (int i = 0; i < a.Length; i++) diff |= a[i] ^ b[i];
            return diff == 0;
        }

        public static bool VerifyTotpCode(string rawCode)
        {
            if (string.IsNullOrWhiteSpace(rawCode)) return false;
            string code = rawCode.Trim();
            if (code.Length != 6) return false;
            for (int i = 0; i < 6; i++)
            {
                if (code[i] < '0' || code[i] > '9') return false;
            }
            long step = NowUtc() / 30L;
            for (long delta = -1; delta <= 1; delta++)
            {
                if (ConstantTimeEquals(code, ComputeTotp(step + delta))) return true;
            }
            return false;
        }

        private static string StatePath(string dataDir)
        {
            return Path.Combine(dataDir, "auth-state.dat");
        }

        private static void WriteProtectedState(string path, string machine, long issuedUtc, long expiresUtc, long lastSeenUtc)
        {
            string dir = Path.GetDirectoryName(path);
            if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
            string payload = "machine=" + machine + "\n"
                           + "issued_utc=" + issuedUtc + "\n"
                           + "expires_utc=" + expiresUtc + "\n"
                           + "last_seen_utc=" + lastSeenUtc + "\n";
            byte[] plain = Encoding.UTF8.GetBytes(payload);
            byte[] cipher = ProtectedData.Protect(plain, Entropy, DataProtectionScope.CurrentUser);
            string tmp = path + ".tmp." + Process.GetCurrentProcess().Id;
            try
            {
                File.WriteAllBytes(tmp, cipher);
                if (File.Exists(path))
                {
                    try { File.Replace(tmp, path, null); return; }
                    catch { }
                }
                try { File.Move(tmp, path); return; }
                catch { }
                File.Copy(tmp, path, true);
            }
            catch
            {
                File.WriteAllBytes(path, cipher);
            }
            finally
            {
                try { if (File.Exists(tmp)) File.Delete(tmp); }
                catch { }
            }
        }

        public static AuthStatus GetStatus(string dataDir)
        {
            var status = new AuthStatus { Authorized = false, Reason = "not_activated" };
            if (string.IsNullOrWhiteSpace(dataDir)) return status;
            string path = StatePath(dataDir);
            if (!File.Exists(path)) return status;

            try
            {
                byte[] cipher = File.ReadAllBytes(path);
                byte[] plain = ProtectedData.Unprotect(cipher, Entropy, DataProtectionScope.CurrentUser);
                string text = Encoding.UTF8.GetString(plain);
                var map = new Dictionary<string, string>(StringComparer.Ordinal);
                foreach (string rawLine in text.Split(new[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries))
                {
                    int idx = rawLine.IndexOf('=');
                    if (idx <= 0) continue;
                    map[rawLine.Substring(0, idx)] = rawLine.Substring(idx + 1);
                }

                string machine, issuedStr, expiresStr, lastStr;
                long issuedUtc, expiresUtc, lastSeenUtc;
                if (!map.TryGetValue("machine", out machine) ||
                    !map.TryGetValue("issued_utc", out issuedStr) || !long.TryParse(issuedStr, out issuedUtc) ||
                    !map.TryGetValue("expires_utc", out expiresStr) || !long.TryParse(expiresStr, out expiresUtc) ||
                    !map.TryGetValue("last_seen_utc", out lastStr) || !long.TryParse(lastStr, out lastSeenUtc))
                {
                    status.Reason = "invalid_state";
                    return status;
                }

                if (!string.Equals(machine, Environment.MachineName, StringComparison.Ordinal))
                {
                    status.Reason = "machine_mismatch";
                    return status;
                }

                long now = NowUtc();
                if (now < issuedUtc - 300 || now < lastSeenUtc - 3600)
                {
                    status.Reason = "clock_rollback";
                    return status;
                }

                if (now >= expiresUtc)
                {
                    status.ExpiresUtc = expiresUtc;
                    status.Reason = "expired";
                    return status;
                }

                if (now > lastSeenUtc + 60)
                {
                    try { WriteProtectedState(path, machine, issuedUtc, expiresUtc, now); }
                    catch { }
                }

                long remaining = expiresUtc - now;
                status.Authorized = true;
                status.ExpiresUtc = expiresUtc;
                status.RemainingSeconds = remaining;
                status.RemainingDays = Math.Max(1, (int)Math.Ceiling(remaining / 86400.0));
                status.Reason = "ok";
                return status;
            }
            catch (CryptographicException)
            {
                status.Reason = "invalid_state";
                return status;
            }
            catch
            {
                status.Reason = "invalid_state";
                return status;
            }
        }

        public static VerifyResult VerifyAndActivate(string dataDir, string code)
        {
            if (!VerifyTotpCode(code))
            {
                return new VerifyResult
                {
                    Verified = false,
                    Error = "授权验证码无效或已过期，请联系管理员获取最新的 6 位授权验证码。"
                };
            }

            long now = NowUtc();
            long expires = now + LeaseSeconds;
            WriteProtectedState(StatePath(dataDir), Environment.MachineName, now, expires, now);
            return new VerifyResult
            {
                Verified = true,
                ExpiresUtc = expires,
                RemainingDays = 31,
                Error = ""
            };
        }

        public static string JsonEscape(string s)
        {
            if (s == null) return "";
            var sb = new StringBuilder(s.Length + 8);
            foreach (char ch in s)
            {
                switch (ch)
                {
                    case '\\': sb.Append("\\\\"); break;
                    case '"': sb.Append("\\\""); break;
                    case '\n': sb.Append("\\n"); break;
                    case '\r': sb.Append("\\r"); break;
                    case '\t': sb.Append("\\t"); break;
                    default:
                        if (ch < 32) sb.AppendFormat("\\u{0:x4}", (int)ch);
                        else sb.Append(ch);
                        break;
                }
            }
            return sb.ToString();
        }

        public static bool IsValidMuMuRoot(string path)
        {
            if (string.IsNullOrWhiteSpace(path)) return false;
            try
            {
                return File.Exists(Path.Combine(path, "nx_main", "mumu-cli.exe"));
            }
            catch
            {
                return false;
            }
        }

        public static string SelectDefaultBaseRoot()
        {
            string legacy = @"E:\AndroidLab\Xiaobudian";
            try
            {
                if (Directory.Exists(Path.Combine(legacy, "Runner")) || IsValidMuMuRoot(Path.Combine(legacy, "MuMu")))
                {
                    return legacy;
                }
            }
            catch { }

            try
            {
                foreach (DriveInfo drive in DriveInfo.GetDrives())
                {
                    if (drive.DriveType == DriveType.Fixed && drive.IsReady)
                    {
                        string root = drive.RootDirectory.FullName;
                        if (!root.StartsWith("C:", StringComparison.OrdinalIgnoreCase) && drive.AvailableFreeSpace > 2L * 1024 * 1024 * 1024)
                        {
                            return Path.Combine(root, "CampusRunner");
                        }
                    }
                }
            }
            catch { }

            return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "CampusRunner");
        }

        private static string TryReadJsonField(string filePath, string fieldName)
        {
            try
            {
                if (!File.Exists(filePath)) return null;
                string raw = File.ReadAllText(filePath, Encoding.UTF8);
                string key = "\"" + fieldName + "\"";
                int idx = raw.IndexOf(key, StringComparison.Ordinal);
                if (idx < 0) return null;
                int colon = raw.IndexOf(':', idx + key.Length);
                if (colon < 0) return null;
                int q1 = raw.IndexOf('"', colon + 1);
                if (q1 < 0) return null;
                var sb = new StringBuilder();
                for (int i = q1 + 1; i < raw.Length; i++)
                {
                    char c = raw[i];
                    if (c == '\\' && i + 1 < raw.Length)
                    {
                        char nxt = raw[++i];
                        if (nxt == '\\' || nxt == '"' || nxt == '/') sb.Append(nxt);
                        else sb.Append(nxt);
                    }
                    else if (c == '"')
                    {
                        return sb.ToString();
                    }
                    else
                    {
                        sb.Append(c);
                    }
                }
            }
            catch { }
            return null;
        }

        private static string NormalizeMuMuCandidate(string rawPath)
        {
            if (string.IsNullOrWhiteSpace(rawPath)) return null;
            string p = rawPath.Trim().Trim('"');
            int comma = p.LastIndexOf(',');
            if (comma > 2 && p.IndexOf(".exe", StringComparison.OrdinalIgnoreCase) > 0)
            {
                p = p.Substring(0, comma).Trim();
            }
            if (File.Exists(p)) p = Path.GetDirectoryName(p);
            if (string.IsNullOrEmpty(p)) return null;
            if (IsValidMuMuRoot(p)) return p;
            string parent = Path.GetDirectoryName(p);
            if (IsValidMuMuRoot(parent)) return parent;
            string grand = parent != null ? Path.GetDirectoryName(parent) : null;
            if (IsValidMuMuRoot(grand)) return grand;
            return null;
        }

        public static string DetectMuMuRoot(string preferredBase)
        {
            var candidates = new List<string>();
            if (!string.IsNullOrWhiteSpace(preferredBase))
            {
                string saved = TryReadJsonField(Path.Combine(preferredBase, "Runner", "data", "config.json"), "mumu_root");
                if (!string.IsNullOrWhiteSpace(saved)) candidates.Add(saved);
                candidates.Add(Path.Combine(preferredBase, "MuMu"));
            }
            candidates.Add(@"E:\AndroidLab\Xiaobudian\MuMu");

            // Check running processes
            try
            {
                foreach (Process proc in Process.GetProcesses())
                {
                    try
                    {
                        if (proc.ProcessName.IndexOf("MuMu", StringComparison.OrdinalIgnoreCase) >= 0)
                        {
                            string found = NormalizeMuMuCandidate(proc.MainModule.FileName);
                            if (found != null) return found;
                        }
                    }
                    catch { }
                }
            }
            catch { }

            // Check Windows Uninstall registry keys
            RegistryKey[] hives = new[] { Registry.LocalMachine, Registry.CurrentUser };
            string[] subKeys = new[]
            {
                @"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
                @"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"
            };
            foreach (RegistryKey hive in hives)
            {
                foreach (string sub in subKeys)
                {
                    try
                    {
                        using (RegistryKey rk = hive.OpenSubKey(sub))
                        {
                            if (rk == null) continue;
                            foreach (string name in rk.GetSubKeyNames())
                            {
                                try
                                {
                                    using (RegistryKey appKey = rk.OpenSubKey(name))
                                    {
                                        if (appKey == null) continue;
                                        string disp = appKey.GetValue("DisplayName") as string ?? "";
                                        if (disp.IndexOf("MuMu", StringComparison.OrdinalIgnoreCase) >= 0 ||
                                            name.IndexOf("MuMu", StringComparison.OrdinalIgnoreCase) >= 0)
                                        {
                                            string loc = NormalizeMuMuCandidate(appKey.GetValue("InstallLocation") as string);
                                            if (loc != null) candidates.Add(loc);
                                            string ico = NormalizeMuMuCandidate(appKey.GetValue("DisplayIcon") as string);
                                            if (ico != null) candidates.Add(ico);
                                            string uninst = NormalizeMuMuCandidate(appKey.GetValue("UninstallString") as string);
                                            if (uninst != null) candidates.Add(uninst);
                                        }
                                    }
                                }
                                catch { }
                            }
                        }
                    }
                    catch { }
                }
            }

            // Check common install paths across fixed drives
            string[] relDirs = new[]
            {
                @"Program Files\Netease\MuMuPlayer-12.0",
                @"Program Files\Netease\MuMu Player 12",
                @"Program Files\Netease\MuMuPlayerGlobal-12.0",
                @"Program Files (x86)\Netease\MuMuPlayer-12.0",
                @"Program Files (x86)\Netease\MuMu Player 12",
                @"Netease\MuMuPlayer-12.0",
                @"Netease\MuMu Player 12",
                @"MuMuPlayer-12.0",
                @"MuMu Player 12",
                @"MuMu",
                @"AndroidLab\Xiaobudian\MuMu"
            };
            try
            {
                foreach (DriveInfo drive in DriveInfo.GetDrives())
                {
                    if (drive.DriveType == DriveType.Fixed && drive.IsReady)
                    {
                        foreach (string rel in relDirs)
                        {
                            candidates.Add(Path.Combine(drive.RootDirectory.FullName, rel));
                        }
                    }
                }
            }
            catch { }

            foreach (string c in candidates)
            {
                string norm = NormalizeMuMuCandidate(c);
                if (norm != null) return norm;
            }
            return "";
        }
    }
}
