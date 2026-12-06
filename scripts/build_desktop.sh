#!/usr/bin/env bash
# Linux build: .NET 8 SDK, NSIS 3, curl, unzip and openssl.
set -euo pipefail
source "$(dirname "$0")/env.sh"
tools="$DATA/desktop/tools"
package="$DATA/desktop/package"
mkdir -p "$tools" "$package"
export DOTNET_CLI_HOME="$DATA/cache/dotnet" DOTNET_NOLOGO=1 DOTNET_CLI_TELEMETRY_OPTOUT=1
fetch() {
    local path="$tools/$1" url="$2" checksum="$3"
    if ! test -f "$path"; then
        curl -fLsS --retry 2 "$url" -o "$path.partial"
        mv "$path.partial" "$path"
    fi
    echo "$checksum  $path" | sha256sum -c -
}
fetch refs.nupkg 'https://api.nuget.org/v3-flatcontainer/microsoft.netframework.referenceassemblies.net48/1.0.3/microsoft.netframework.referenceassemblies.net48.1.0.3.nupkg' 8a7e348538e7eb91351696911689f49e3d4f63f8bab517432bbe159b8b1104a2
fetch webview.nupkg 'https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/1.0.2903.40/microsoft.web.webview2.1.0.2903.40.nupkg' ef128016dd1e51c59178c827ed5b8aa3322c57afa8675d930f8109505542ad74
unzip -qo "$tools/refs.nupkg" 'build/.NETFramework/v4.8/*.dll' -d "$tools/ref"
ref="$tools/ref/build/.NETFramework/v4.8"
unzip -joq "$tools/webview.nupkg" 'lib/net462/Microsoft.Web.WebView2.Core.dll' 'lib/net462/Microsoft.Web.WebView2.WinForms.dll' 'build/native/x64/WebView2Loader.dll' LICENSE.txt NOTICE.txt -d "$package"
sdk=${DOTNET_BIN:-dotnet}
sdkrow=$("$sdk" --list-sdks | awk '/^8\./{row=$0} END{print row}')
[[ -n "$sdkrow" ]] || { echo 'This build requires .NET SDK 8.' >&2; exit 1; }
sdkbase=${sdkrow#*[}; sdkbase=${sdkbase%]}
compiler="$sdkbase/${sdkrow%% *}/Roslyn/bincore/csc.dll"
refs=()
for name in mscorlib System System.Core System.Drawing System.Windows.Forms System.Web.Extensions Microsoft.VisualBasic; do refs+=("-r:$ref/$name.dll"); done
"$sdk" "$compiler" -nologo -noconfig -nostdlib -utf8output -deterministic+ -target:winexe -platform:x64 -out:"$package/WatchRoom.exe" "${refs[@]}" \
    -r:"$package/Microsoft.Web.WebView2.WinForms.dll" -r:"$package/Microsoft.Web.WebView2.Core.dll" "-resource:$ROOT/desktop/live-extension/media.js,media.js" "-resource:$ROOT/desktop/live-extension/account.js,account.js" "$ROOT/desktop/windows/LivePlayer.cs" "$ROOT/desktop/windows/Program.cs" "$ROOT/desktop/windows/Campus.cs"
openssl x509 -in "$DATA/tls/watch-room-ca.crt" -outform der -out "$package/WatchRoomCampus.cer"
"${MAKENSIS:-makensis}" -V2 "-DPACKAGE=$package" "$ROOT/desktop/windows/installer.nsi"
publish="$DATA/media/desktop"
mkdir -p "$publish"
install -m644 "$package/WatchRoom-Setup-x64.exe" "$publish/WatchRoom-Setup-x64.exe.next"
mv -f "$publish/WatchRoom-Setup-x64.exe.next" "$publish/WatchRoom-Setup-x64.exe"
sha256sum "$publish/WatchRoom-Setup-x64.exe"
