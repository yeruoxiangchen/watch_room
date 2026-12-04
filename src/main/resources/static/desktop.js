'use strict';
(() => {
  if (navigator.userAgent.includes('WatchRoomDesktop/')) document.querySelector('#desktop-download').hidden = true;
  const form = document.querySelector('#create');
  const lobby = document.querySelector('#lobby');
  const output = document.querySelector('#create-status');
  const droppingFiles = event => Array.from(event.dataTransfer.types).includes('Files');
  window.addEventListener('dragover', event => {
    if (droppingFiles(event)) {
      event.preventDefault();
      event.dataTransfer.dropEffect = lobby.hidden ? 'none' : 'copy';
    }
  });
  window.addEventListener('drop', event => {
    if (!droppingFiles(event)) return;
    event.preventDefault();
    if (lobby.hidden || form.querySelector('button[type=submit]').disabled) return;
    const files = event.dataTransfer.files;
    const file = files[0];
    if (files.length !== 1 || !/\.(webm|mp4)$/i.test(file.name) || !file.size || file.size > 256 * 1024 * 1024) {
      output.textContent = '请拖入一个 256 MiB 以内的非空 MP4 或 WebM 视频。';
      return;
    }
    form.querySelector('[value=upload]').click();
    document.querySelector('#create-file').files = files;
    output.textContent = '已选择 ' + file.name + '，点击创建房间后上传。';
    form.scrollIntoView({block: 'center'});
  });
})();
