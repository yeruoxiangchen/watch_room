using System;

namespace WatchRoom {
    internal static class Campus {
        public const string Home = "https://10.102.33.100:19843/";
        public static string StartUrl(string argument) {
            const string prefix = "watchroom://join/";
            Guid id;
            if (argument != null && argument.StartsWith(prefix, StringComparison.OrdinalIgnoreCase) &&
                Guid.TryParseExact(argument.Substring(prefix.Length), "D", out id))
                return Home + "?invite=" + id.ToString("D");
            return null;
        }
        public static Guid? RoomId(string address) {
            if (!IsCampus(address)) return null;
            var uri = new Uri(address);
            if (uri.AbsolutePath != "/") return null;
            foreach (var pair in uri.Query.TrimStart('?').Split('&')) {
                var kv = pair.Split('=');
                Guid room;
                if (kv.Length == 2 && (kv[0] == "room" || kv[0] == "invite") &&
                    Guid.TryParseExact(kv[1], "D", out room)) return room;
            }
            return null;
        }
        public static bool SameRoom(string current, string target) {
            var id = RoomId(current);
            return id.HasValue && id == RoomId(target);
        }
        public static bool IsIdlePage(string url) {
            return IsCampus(url) && new Uri(url).AbsolutePath == "/" && new Uri(url).Query.Length == 0;
        }
        public static bool IsCampus(string value) {
            Uri uri;
            return Uri.TryCreate(value, UriKind.Absolute, out uri) && uri.Scheme == "https" &&
                uri.Host == "10.102.33.100" && uri.Port == 19843 && uri.UserInfo.Length == 0;
        }
    }

}
