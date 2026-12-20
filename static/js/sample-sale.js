// A local illustration only. No customer, inventory or payment requests.
const products = Array.from(document.querySelectorAll('[data-price]'));
const sale = document.querySelector('#sale');
const cart = document.querySelector('#cart');
let stock, qty;
function render(message) {
  const total = products.reduce((sum, item, i) => sum + qty[i] * Number(item.dataset.price), 0);
  const rows = products.map((item, i) => {
    item.disabled = qty[i] === stock[i];
    return qty[i] ? item.dataset.name + ' × ' + qty[i] : '';
  });
  cart.textContent = message || rows.filter(Boolean).join('  ·  ') || 'Tap a product to add it.';
  sale.disabled = !total;
  sale.textContent = 'Complete sample sale  ·  ₱' + total.toFixed(2);
  document.querySelector('#stock').textContent = 'Stock  ·  ' +
    products.map((item, i) => item.dataset.name + ' ' + stock[i]).join('   /   ');
}
function reset() {
  stock = products.map(item => Number(item.dataset.stock));
  qty = [1, 1, 0];
  render();
}
products.forEach((item, i) => item.onclick = () => { qty[i]++; render(); });
sale.onclick = () => {
  stock = stock.map((count, i) => count - qty[i]);
  qty.fill(0);
  render('Sample sale complete. Stock updated below.');
};
document.querySelector('#reset').onclick = reset;
reset();
