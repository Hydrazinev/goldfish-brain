// Website interaction regression check. Uses isolated WebKit, never Chrome or app data.
// Serve site/ on 127.0.0.1:8773, then compile/run with xcrun swiftc.
import AppKit
import WebKit

@MainActor final class WebsiteCheck: NSObject, NSApplicationDelegate, WKNavigationDelegate {
    var web: WKWebView!
    var started = false
    func applicationDidFinishLaunching(_ notification: Notification) {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        web = WKWebView(frame:NSRect(x:0,y:0,width:1280,height:1000),configuration:config)
        web.navigationDelegate = self
        web.load(URLRequest(url:URL(string:CommandLine.arguments.dropFirst().first ?? "http://127.0.0.1:8773/")!))
        DispatchQueue.main.asyncAfter(deadline:.now()+35) { print("FAIL: website check timed out"); exit(1) }
    }
    func webView(_ view:WKWebView,didFinish navigation:WKNavigation!) {
        guard !started else { return }; started = true
        Task { @MainActor in
            do { try await run(); print("PASS: website preview, install links, copy success/fallback and responsive layout"); exit(0) }
            catch { print("FAIL: \(error)"); exit(1) }
        }
    }
    func js(_ source:String) async throws -> Any? { try await web.evaluateJavaScript(source) }
    func run() async throws {
        try await Task.sleep(nanoseconds:300_000_000)
        for width in [1280,390,320] {
            web.frame=NSRect(x:0,y:0,width:width,height:1000)
            try await Task.sleep(nanoseconds:100_000_000)
            _ = try await js(#"""
            (()=>{
              const assert=(ok,message)=>{if(!ok)throw Error(message)};
              const preview=[...document.querySelectorAll('.hero-actions a,.hero-actions button')].find(x=>x.textContent.trim()==='Try the preview');
              assert(preview,'Preview button missing');preview.click();
              const dialog=document.querySelector('dialog[open]');
              assert(dialog?.querySelector('.hero-demo'),'Preview button must open an interactive preview, not just change the page hash');
              assert(document.querySelectorAll('#preview').length===1,'Duplicate preview IDs');
              for(const name of ['ask','react','identify']){
                dialog.querySelector('[data-demo='+name+']').click();
                const active=[...dialog.querySelectorAll('.demo-view')].filter(x=>!x.hidden);
                assert(active.length===1&&active[0].id===name+'-demo','Wrong active preview');
              }
              assert(dialog.getBoundingClientRect().width<=innerWidth,'Preview overflows viewport');
              dialog.querySelector('[data-preview-close]').click();
              assert(!dialog.open,'Close button failed');
              return true;
            })()
            """#)
            // Native close dispatches its event asynchronously; verify restored DOM on the next turn.
            try await Task.sleep(nanoseconds:100_000_000)
            _ = try await js(#"""
            (()=>{
              const assert=(ok,message)=>{if(!ok)throw Error(message)};
              assert(document.querySelector('.hero>#preview'),'Dialog close did not restore the preview');
              document.querySelector('#open-preview').click();
              document.querySelector('dialog[open]').close();return true;
            })()
            """#)
            try await Task.sleep(nanoseconds:100_000_000)
            _ = try await js(#"""
            (()=>{
              const assert=(ok,message)=>{if(!ok)throw Error(message)};
              assert(document.querySelector('.hero>#preview'),'Repeated dialog close did not restore the preview');
              const links=[...document.querySelectorAll('a[href="#installation"]')];
              assert(links.length>=2,'Install must be accessible from the header and hero');
              for(const link of links){
                document.querySelector('#installation').open=false;link.click();
                assert(document.querySelector('#installation').open,'Install link did not reveal the Terminal command');
              }
              assert(document.querySelector('#install-command').getBoundingClientRect().height>0,'Command is hidden');
              assert(document.documentElement.scrollWidth<=innerWidth+1,'Page overflows viewport');
              Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async text=>{window.__copiedCommand=text}}});
              document.querySelector('#copy-command').click();return true;
            })()
            """#)
            try await Task.sleep(nanoseconds:100_000_000)
            _ = try await js(#"""
            (()=>{
              const assert=(ok,message)=>{if(!ok)throw Error(message)};
              assert(window.__copiedCommand===document.querySelector('#install-command').textContent.trim(),'Wrong command copied');
              assert(document.querySelector('#copy-status').textContent.includes('Copied'),'Missing copy confirmation');
              navigator.clipboard.writeText=async()=>{throw Error('Clipboard unavailable')};
              document.querySelector('#copy-command').click();return true;
            })()
            """#)
            try await Task.sleep(nanoseconds:100_000_000)
            _ = try await js(#"""
            (()=>{
              if(!document.querySelector('#copy-status').textContent.includes('Command selected'))throw Error('Copy fallback missing');
              if(getSelection().toString()!==document.querySelector('#install-command').textContent)throw Error('Command not selected');
              if(document.querySelector('#copy-command').disabled)throw Error('Copy button stayed disabled');
              document.querySelectorAll('details').forEach(x=>x.open=false);window.scrollTo(0,0);return true;
            })()
            """#)
        }
    }
}
MainActor.assumeIsolated {
    let app=NSApplication.shared
    app.setActivationPolicy(.prohibited)
    let delegate=WebsiteCheck()
    app.delegate=delegate
    app.run()
}
