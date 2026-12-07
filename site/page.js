document.querySelectorAll('button[data-copy]').forEach(button => {
  button.hidden = false;
  button.addEventListener('click', async () => {
    await navigator.clipboard.writeText(button.dataset.copy);
    button.textContent = 'copied';
    button.classList.add('done');
    setTimeout(() => { button.textContent = 'copy'; button.classList.remove('done'); }, 1200);
  });
});

const viewer = document.querySelector('.viewer');
const full = viewer.querySelector('img');
document.querySelectorAll('.thumb').forEach(thumb => {
  thumb.addEventListener('click', () => {
    full.src = thumb.dataset.src;
    full.alt = thumb.querySelector('img').alt;
    viewer.showModal();
  });
});
viewer.addEventListener('click', () => viewer.close());
