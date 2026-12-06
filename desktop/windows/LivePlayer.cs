using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace WatchRoom {
    internal sealed class LivePlayer : IDisposable {
        static readonly Regex Source = new Regex(@"^https://(?:www\.huya\.com/[\w-]{1,64}|www\.douyu\.com/[\w-]{1,64}|live\.douyin\.com/[0-9]{1,24}|www\.youtube\.com/(?:live/[\w-]{11}|watch\?v=[\w-]{11}))$");
        readonly JavaScriptSerializer json = new JavaScriptSerializer();
        readonly string driver, accountDriver;
        Form popup;
        WebView2 view;
        string source;
        public LivePlayer() {
            using(var input=Assembly.GetExecutingAssembly().GetManifestResourceStream("media.js"))
            using(var reader=new StreamReader(input)) driver=reader.ReadToEnd();
            using(var input=Assembly.GetExecutingAssembly().GetManifestResourceStream("account.js"))
            using(var reader=new StreamReader(input)) accountDriver=reader.ReadToEnd();
        }
        static bool SameSource(string actual,string expected) {
            Uri a,b;
            if(!Uri.TryCreate(actual,UriKind.Absolute,out a) || !Uri.TryCreate(expected,UriKind.Absolute,out b)
                || a.GetLeftPart(UriPartial.Authority)!=b.GetLeftPart(UriPartial.Authority))return false;
            if(a.AbsolutePath.TrimEnd('/')==b.AbsolutePath.TrimEnd('/') && a.AbsolutePath!="/watch")return true;
            if(a.Host!="www.youtube.com" || a.AbsolutePath!="/watch")return false;
            string id=b.AbsolutePath=="/watch"?b.Query.Substring(3):b.AbsolutePath.Substring(6);
            return Regex.IsMatch(a.Query,@"(?:^\?|&)v="+Regex.Escape(id)+@"(?:&|$)");
        }
        public async void Receive(CoreWebView2 room,CoreWebView2WebMessageReceivedEventArgs e) {
            if(!Campus.RoomId(e.Source).HasValue || e.Source!=room.Source)return;
            int id=0;
            object result=new {waiting=true};
            try {
                var m=json.Deserialize<Dictionary<string,object>>(e.WebMessageAsJson);
                if(m==null || !m.ContainsKey("channel") || !Equals(m["channel"],"watch-native-request"))return;
                var url=(string)m["source"];id=Convert.ToInt32(m["id"]);
                if(!Source.IsMatch(url))return;
                var command=(string)m["command"];
                bool accountCommand=command=="identity" || command=="qualities" || command=="chooseQuality";
                if(command=="open") {
                    if(popup==null || source!=url) {
                        Dispose();
                        var window=new Form {Text="直播原站 · 登录与画质",Size=new Size(1000,650)};
                        var child=new WebView2 {Dock=DockStyle.Fill};
                        popup=window;view=child;source=url;
                        window.Controls.Add(child);
                        window.FormClosed+=(s,a)=>{if(popup==window){popup=null;view=null;source=null;}};
                        window.Show();
                        await child.EnsureCoreWebView2Async(room.Environment);
                        if(view!=child)return;
                        child.CoreWebView2.Navigate(url);
                    } else popup.Activate();
                    result=new {opened=true};
                } else if(url==source && command=="close"){Dispose();result=new {};}
                else if(url==source && (accountCommand || command=="sample" || command=="control") && view!=null &&
                        view.CoreWebView2!=null && SameSource(view.CoreWebView2.Source,url)) {
                    // Only pass the small, typed playback protocol to the original player.
                    var opts=(Dictionary<string,object>)m["options"];
                    var filtered=new Dictionary<string,object>();
                    foreach(var k in new[]{"play","pause","edge","muted","program","delay","volume","openMenu"}) {
                        object v;
                        if(opts.TryGetValue(k,out v) && (v is bool || v is int || v is long || v is decimal || v is double))filtered[k]=v;
                    }
                    if(accountCommand) foreach(var k in new[]{"account","label"}) {
                        object v;
                        if(opts.TryGetValue(k,out v) && v is string && ((string)v).Length<=120)filtered[k]=v;
                    }
                    var value=await view.CoreWebView2.ExecuteScriptAsync("("+ (accountCommand ? accountDriver : driver)+")("+json.Serialize(command)+","+json.Serialize(filtered)+")");
                    result=json.DeserializeObject(value);
                }
            } catch {result=new {error="原站播放器连接失败，请重试"};}
            try {if(room.Source==e.Source)room.PostWebMessageAsJson(json.Serialize(new {channel="watch-native-reply",id=id,result=result}));}catch(InvalidOperationException){}
            catch(System.Runtime.InteropServices.COMException){}
        }
        public void Dispose(){var f=popup;popup=null;view=null;source=null;if(f!=null)f.Dispose();}
    }
}
