// Ano no rodapé
document.getElementById('ano').textContent = new Date().getFullYear();

// Menu mobile
const toggle = document.querySelector('.menu-toggle');
const menu = document.getElementById('menu');
toggle.addEventListener('click', () => menu.classList.toggle('open'));
menu.querySelectorAll('a').forEach(a => a.addEventListener('click', () => menu.classList.remove('open')));

// Formulário (demonstração: não envia para nenhum servidor)
document.getElementById('form').addEventListener('submit', (e) => {
  e.preventDefault();
  document.getElementById('msg').textContent = 'Mensagem enviada! Entraremos em contato em breve.';
  e.target.reset();
});
