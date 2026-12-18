import { useState } from "react";
import { apiUrl } from "../../core/api/client";

const program = (name) => new URL(apiUrl(`/api/programs/${name}`), window.location.href).href;

function Command({ text }) {
  const [copied, setCopied] = useState(false);
  const copy = () => void navigator.clipboard?.writeText(text).then(() => setCopied(true), () => {});
  return <>
    <pre className="mediaCommand">{text}</pre>
    <div className="actionRow"><button type="button" onClick={copy}>{copied ? "Copied" : "Copy the line"}</button></div>
  </>;
}

// Everything a business does to download with its own computer, step by step, for someone who has never used a terminal.
export function DownloadsSetup() {
  const [system, setSystem] = useState(() => (/Linux|X11/.test(navigator.userAgent) ? "linux" : "windows"));
  const windows = system === "windows";
  return (
    <div className="mediaGuide">
      <h3>What you need</h3>
      <ul>
        <li>{windows ? "A computer or laptop with Windows 10 or 11 (64-bit)." : "A computer or laptop with Linux (Ubuntu, Mint, Debian or similar)."} A Mac, phone or tablet cannot do it.</li>
        <li>Google Chrome or Microsoft Edge, with this page open in it.</li>
        <li>Internet. The setup downloads about 150 MB, once.</li>
      </ul>
      <label className="mediaSystem">This computer has <select value={system} onChange={(event) => setSystem(event.target.value)}>
        <option value="windows">Windows</option><option value="linux">Linux</option></select></label>
      <h3>Set it up (once on each computer)</h3>
      {windows ? <ol>
        <li>Copy this line:<Command key="windows" text={`irm ${program("dukaflow-downloads.ps1")} | iex`} /></li>
        <li>Press the <b>Windows key</b> on the keyboard, type <b>PowerShell</b>, and press <b>Enter</b>. A window with writing opens.</li>
        <li>Click inside that window, press <b>Ctrl + V</b> to paste the line, then press <b>Enter</b>. If Windows warns about pasting, choose <b>Paste anyway</b>.</li>
        <li>Wait. It shows steps 1 to 4 and takes about 5 minutes, longer on slow internet. Do not close it before it says <b>DONE</b>. If it says <b>NOT DONE</b>, it also says why: check the internet and paste the line again.</li>
        <li>Close that window and come back to this page.</li>
      </ol> : <ol>
        <li>Open the <b>Terminal</b> (Ctrl + Alt + T on most computers).</li>
        <li>Paste this with <b>Ctrl + Shift + V</b>, press <b>Enter</b>, and type the computer&apos;s password if asked:<Command key="tools" text="sudo apt install -y python3-venv curl" /></li>
        <li>Then paste this one the same way and press <b>Enter</b>:<Command key="linux" text={`python3 -m venv ~/.dukaflow && ~/.dukaflow/bin/pip install -U "yt-dlp[default]" deno imageio-ffmpeg && curl -fsSL ${program("dukaflow-downloads.py")} -o ~/.dukaflow/dukaflow-downloads.py && ~/.dukaflow/bin/python ~/.dukaflow/dukaflow-downloads.py --always`} /></li>
        <li>Wait until it says <b>Ready</b>, then close the terminal and come back to this page.</li>
      </ol>}
      <p>This page then connects by itself. If the browser asks to reach other apps or devices, choose <b>Allow</b>. From then on the program starts with the computer: nobody has to do this again.</p>
      <h3>Download songs and videos</h3>
      <ol>
        <li>On YouTube, copy the link of the song, video, Short, mixtape or playlist. On Facebook, open the video or reel, press <b>Share</b>, then <b>Copy link</b>. Only public Facebook videos work, not private ones or those in closed groups.</li>
        <li>Paste it under <b>YouTube or Facebook links</b>. For many, put one on each line.</li>
        <li>Choose <b>MP3</b> for music or <b>MP4</b> for video, and press <b>Check links</b>.</li>
        <li>For a mixtape or playlist, choose all of it or tick the songs wanted.</li>
        <li>Correct the titles or the order if you like, press <b>Browse</b> to choose the folder or flash drive, then press <b>Download</b>.</li>
        <li>Keep this page open until it says the files are saved.</li>
      </ol>
      <h3>If something goes wrong</h3>
      <ul>
        <li><b>It does not connect:</b> restart the computer and open this page again. If it still does not, do the setup once more; it repairs itself.</li>
        <li><b>You chose Block by mistake:</b> click the sign at the left of the address at the top of the browser, allow access to apps on this device (or the local network), and refresh.</li>
        <li><b>Downloads worked before and now fail:</b> YouTube and Facebook change now and then. Do the setup once more to get the newest version.</li>
        <li><b>Another computer:</b> each one downloads for itself, so do the setup there too. No other business can use yours.</li>
      </ul>
    </div>
  );
}
