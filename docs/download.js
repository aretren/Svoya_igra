/* Prefer the tested all-in-one Windows build once the release exists.
   If release discovery is unavailable, the local ZIP launcher remains usable. */
(async()=>{
  const release='https://api.github.com/repos/aretren/Svoya_igra/releases/tags/v0.3';
  const expected='https://github.com/aretren/Svoya_igra/releases/download/v0.3/Efir.exe';
  try {
    const response=await fetch(release,{headers:{Accept:'application/vnd.github+json'},cache:'no-store'});
    if(!response.ok)return;
    const data=await response.json();
    if(data.draft||data.prerelease||data.tag_name!=='v0.3'||!Array.isArray(data.assets))return;
    if(!data.assets.some(a=>a.name==='Efir.exe'&&a.browser_download_url===expected&&a.state==='uploaded'&&a.size>1000000))return;
    document.querySelectorAll('[data-download]').forEach(a=>{a.href=expected;a.removeAttribute('download')});
    document.querySelectorAll('[data-format]').forEach(el=>{el.textContent='EXE · Windows x64 · Без установки'});
    document.querySelector('[data-compat]').textContent='Windows 10/11 x64 · Сервер и игра в одном файле';
    document.querySelector('[data-start-title]').textContent='Скачайте и запустите';
    document.querySelector('[data-start-copy]').textContent='Дважды щёлкните по Efir.exe на компьютере с телевизором. Браузер откроет игру.';
    document.querySelector('[data-req]').textContent='Efir.exe — автономный файл. Устанавливать Python или запускать отдельный сервер не нужно.';
    document.querySelector('[data-offline]').textContent='Нет. В Efir.exe все компоненты уже внутри. После скачивания достаточно одной домашней сети.';
    document.getElementById('fallbackDownload').hidden=false;
  }catch{/* Leave the working ZIP download in place. */}
})();
