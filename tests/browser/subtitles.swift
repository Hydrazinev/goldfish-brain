// Isolated WebKit check. Start evaluation_server.py on 8769 first; never uses real Chrome/data/keys.
// xcrun swiftc tests/browser/subtitles.swift -o /private/tmp/goldfish-subtitle-browser
import AppKit
import WebKit

final class SubtitleBrowserCheck: NSObject, NSApplicationDelegate, WKNavigationDelegate {
    var web: WKWebView!
    var started = false
    func applicationDidFinishLaunching(_ notification: Notification) {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        web = WKWebView(frame:NSRect(x:0,y:0,width:1080,height:1000),configuration:configuration)
        web.navigationDelegate = self
        web.load(URLRequest(url:URL(string:"http://127.0.0.1:8769/ui/#/settings")!))
        DispatchQueue.main.asyncAfter(deadline:.now()+45) { print("FAIL: Subtitle browser check timed out"); exit(1) }
    }
    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard !started else { return }; started = true
        do {
            let scripts = try JSONSerialization.jsonObject(with:Data(contentsOf:URL(fileURLWithPath:"/private/tmp/goldfish-subtitle-scripts.json"))) as! [String:String]
            let script = #"""
            const assert=(v,m)=>{if(!v)throw Error(m)};
            const wait=async f=>{for(let i=0;i<150;i++){if(f())return;await new Promise(r=>setTimeout(r,100))}throw Error('Timed out: '+f)};
            const button=(n,t)=>[...n.querySelectorAll('button')].find(b=>b.textContent.trim()===t);
            const get=async p=>await(await fetch('/api'+p)).json();
            const post=async(p,b)=>await fetch('/api'+p,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)});
            await wait(()=>document.querySelector('#subtitle-context'));
            let host=document.querySelector('[aria-label="Subtitle context settings"]');
            document.querySelector('#subtitle-context').checked=true;
            document.querySelector('#subtitle-ai').checked=false;
            button(host,'Save subtitle settings').click();
            await wait(()=>host.textContent.includes('Subtitle settings saved.'));
            let settings=await get('/subtitles/settings');
            assert(settings.enabled&&!settings.generate_notes,'Real Settings form did not save');
            const state=await get('/state');
            let response=await post('/subtitles/observe',{show_id:'fixture',season:1,episode:2,
              playback:{watch_id:'55',duration:1000,seconds:60,context_epoch:state.subtitle_epoch,subtitle:'Mara checks the gate.'}});
            assert(response.ok,'Fixture caption did not save');
            assert((await get('/subtitles/settings')).stored_lines===1,'Caption not persisted');

            location.hash='#/library';
            await wait(()=>document.querySelector('.show'));
            const card=[...document.querySelectorAll('.show')].find(e=>e.querySelector('h2').textContent==='Fixture');
            card.querySelector('.chars-toggle').click();
            await wait(()=>card.querySelector('[aria-label="Edit notes for Mara Ellis"]'));
            card.querySelector('[aria-label="Edit notes for Mara Ellis"]').click();
            await wait(()=>document.querySelector('[aria-label="Verified scene fact"]'));
            const field=name=>document.querySelector('[aria-label="'+name+'"]');
            field('Marker season').value='1';field('Marker episode').value='2';
            field('Netflix video ID').value='55';field('Video duration in seconds').value='1000';
            field('Reveal time in seconds').value='60';field('Verified scene fact').value='Mara checks the gate.';
            const editor=field('Verified scene fact').closest('details');editor.open=true;
            button(editor,'Save verified marker').click();
            await wait(()=>editor.textContent.includes('Confirm the fact'));
            document.querySelector('#marker-verified-mara').checked=true;
            button(editor,'Save verified marker').click();
            await wait(()=>editor.textContent.includes('Verified marker saved.'));
            assert((await get('/characters/mara/timeline')).events.length===0,'Current episode leaked in default Library view');
            assert((await get('/characters/mara/timeline?all=1')).events.length===1,'Verified marker did not persist');

            location.hash='#/settings';await wait(()=>document.querySelector('#subtitle-context'));
            host=document.querySelector('[aria-label="Subtitle context settings"]');
            button(host,'Delete subtitle data').click();
            await wait(()=>document.querySelector('dialog[open]'));
            button(document.querySelector('dialog[open]'),'Cancel').click();
            assert((await get('/subtitles/settings')).stored_lines===1,'Cancel deleted subtitle data');
            button(host,'Delete subtitle data').click();await wait(()=>document.querySelector('dialog[open]'));
            button(document.querySelector('dialog[open]'),'Delete subtitle data').click();
            await wait(()=>!document.querySelector('dialog[open]'));
            settings=await get('/subtitles/settings');
            assert(!settings.enabled&&settings.stored_lines===0,'Confirmed subtitle deletion failed');
            assert((await get('/characters/mara/timeline?all=1')).events.length===1,'Deletion removed verified marker');

            // Exercise the exact compiled production scripts against real DOM nodes and controlled clocks.
            const video=document.createElement('video'),caption=document.createElement('div');
            caption.className='player-timedtext-text-container';document.body.append(video,caption);
            let seconds=60,tracks=[];
            Object.defineProperties(video,{duration:{get:()=>1000},currentTime:{get:()=>seconds},
              seeking:{get:()=>false},textTracks:{get:()=>tracks}});
            const run=(code,hostname='www.netflix.com')=>JSON.parse(new Function('location','return '+code)({hostname,pathname:'/watch/55'})||'null');
            assert(run(clockJS).subtitle===null,'Progress-only read collected text');
            tracks=[{mode:'showing',activeCues:[{startTime:50,endTime:70,text:'Current cue.'},
              {startTime:80,endTime:90,text:'FUTURE CUE.'}],get cues(){throw Error('Must never enumerate transcript')}}];
            assert(run(captionJS).subtitle==='Current cue.','Active cue bounds failed');
            assert(run(captionJS,'evil.example')===null,'Foreign host accepted');
            tracks=[];caption.innerText='Stale DOM line.';
            assert(run(captionJS).subtitle===null,'DOM captions accepted before a clear boundary');
            caption.innerText='';run(captionJS);caption.innerText='Fresh visible line.';
            assert(run(captionJS).subtitle==='Fresh visible line.','Visible Netflix DOM caption not read');
            seconds=20;video.dispatchEvent(new Event('seeking'));
            assert(run(captionJS).subtitle===null,'A stale later subtitle was relabelled after rewind');
            caption.innerText='';run(captionJS);caption.innerText='New line after rewind.';
            assert(run(captionJS).subtitle==='New line after rewind.','DOM caption did not resume after safe clear');
            video.remove();caption.remove();
            return JSON.stringify({passed:true,engine:'WebKit',checks:['Settings save','local observation','verified marker save validation',
              'spoiler opt-in','delete confirmation and cancel','existing markers preserved','active-cue prefix only','foreign host',
              'visible DOM fallback','stale DOM after rewind','default clock does not read captions']});
            """#
            webView.callAsyncJavaScript(script,arguments:["clockJS":scripts["clock"]!,"captionJS":scripts["captions"]!],in:nil,in:.page) { result in
                switch result {
                case .success(let value): print(value ?? "No result"); exit(0)
                case .failure(let error): print("FAIL: \(error)"); exit(1)
                }
            }
        } catch { print("FAIL: \(error)"); exit(1) }
    }
}

let app=NSApplication.shared
app.setActivationPolicy(.prohibited)
let driver=SubtitleBrowserCheck()
app.delegate=driver
app.run()
