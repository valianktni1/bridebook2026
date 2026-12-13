document.querySelectorAll('details.everyday-guide').forEach(guide => {
  guide.addEventListener('toggle', () => {
    if (!guide.open) guide.querySelector('video')?.pause();
  });
});
