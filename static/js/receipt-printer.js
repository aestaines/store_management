// The operating system and browser choose the destination. Never send a job to a typed address.
window.receiptPrinter = (() => {
  const paperWidth = format => format === 'roll57' ? 57 : format?.endsWith('58') ? 58 : 80;

  function layout(doc, settings = {}) {
    const format = settings.receipt_format || 'roll80';
    const width = paperWidth(format);
    const count = [2, 3].includes(Number(settings.receipt_copies)) ? Number(settings.receipt_copies) : 1;
    const sheet = format.startsWith('a4');
    const style = doc.createElement('style');
    style.textContent = `
      @page { size:${sheet ? 'A4 portrait' : 'auto'}; margin:${sheet ? '10mm' : '0'}; }
      .receipt { width:${width}mm; box-sizing:border-box; max-width:100%; overflow-wrap:anywhere;
                 padding:2mm max(0px, calc((min(100%, ${width}mm) - ${width <= 58 ? 48 : 72}mm) / 2)); font-size:${width <= 58 ? 10 : 12}px; }
      .receipt table { width:100%; }
      .receipt td.r { overflow-wrap:anywhere; }
      .receipt + .receipt { break-before:page; }
      .receipt tr { break-inside:avoid; }
      @media print { .receipt { margin:0; } }
    `;
    doc.head.append(style);
    const original = doc.querySelector('.receipt');
    for (let i = 1; i < count; i++) doc.body.append(original.cloneNode(true));
  }

  function test(settings, terminal, status) {
    let frame = document.getElementById('testReceiptFrame');
    if (!frame) {
      frame = document.createElement('iframe');
      frame.id = 'testReceiptFrame';
      frame.title = 'Printer test';
      frame.tabIndex = -1;
      frame.setAttribute('aria-hidden', 'true');
      frame.style.cssText = 'position:fixed;left:-10000px;width:320px;height:100px;border:0';
      document.body.append(frame);
    }
    try {
      const doc = frame.contentDocument;
      doc.head.replaceChildren();
      doc.title = 'POS printer test';
      const receipt = doc.createElement('div');
      receipt.className = 'receipt';
      receipt.style.cssText = 'font-family:monospace;white-space:pre-wrap;text-align:center;line-height:1.6;color:black';
      receipt.textContent = [
        'AESBizNiz', 'TEST ONLY · NOT A SALE', terminal,
        settings.printer_label || 'Browser printer', paperWidth(settings.receipt_format) + ' mm',
        '------------------------', 'Sample item × 2', 'TOTAL   ₱123.45',
        '------------------------', 'Check both edges and the peso symbol.'
      ].join('\n');
      doc.body.style.margin = '0';
      doc.body.replaceChildren(receipt);
      layout(doc, settings);
      frame.contentWindow.print();
      status.textContent = 'Test requested. Check the printer output.';
    } catch {
      status.textContent = 'Could not open printing. Check your browser settings.';
    }
  }

  const branches = document.getElementById('terminal-branches');
  if (branches) {
    const map = JSON.parse(branches.textContent);
    const store = document.getElementById('id_store');
    const terminal = document.getElementById('id_terminal');
    const options = Array.from(terminal.options);
    function filterTerminals() {
      const previous = terminal.value;
      const matches = options.filter(o => !o.value || String(map[o.value]) === store.value);
      terminal.replaceChildren(...matches);
      terminal.value = matches.some(o => o.value === previous) ? previous : '';
      terminal.dispatchEvent(new Event('change', {bubbles:true}));
    }
    store.addEventListener('change', filterTerminals);
    filterTerminals();
  }
  const button = document.getElementById('printerTest');
  if (button) button.addEventListener('click', () => {
    const value = name => button.form.elements.namedItem(name)?.value;
    test({printer_label:value('printer_label') ?? value('connection'), receipt_format:value('receipt_format'),
          receipt_copies:value('receipt_copies')}, value('name'), document.getElementById('printerTestStatus'));
  });
  return {layout, test};
})();
