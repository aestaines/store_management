// The operating system and browser choose the destination. Never send a job to a typed address.
window.receiptPrinter = (() => {
  function layout(doc, settings = {}) {
    const format = settings.receipt_format || 'roll80';
    const width = format.endsWith('58') ? 58 : 80;
    const count = [2, 3].includes(Number(settings.receipt_copies)) ? Number(settings.receipt_copies) : 1;
    const sheet = format.startsWith('a4');
    const style = doc.createElement('style');
    style.textContent = `
      @page { size:${sheet ? 'A4 portrait' : 'auto'}; margin:${sheet ? '10mm' : '0'}; }
      .receipt { width:${width}mm; box-sizing:border-box; max-width:100%; overflow-wrap:anywhere;
                 padding:2mm; font-size:${width === 58 ? 10 : 12}px; }
      .receipt td.r { white-space:nowrap; }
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
        settings.printer_label || 'Browser printer', (settings.receipt_format || 'roll80').endsWith('58') ? '58 mm' : '80 mm',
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

  const button = document.getElementById('printerTest');
  if (button) button.addEventListener('click', () => {
    const value = name => button.form.elements.namedItem(name).value;
    test({printer_label:value('printer_label'), receipt_format:value('receipt_format'),
          receipt_copies:value('receipt_copies')}, value('name'), document.getElementById('printerTestStatus'));
  });
  return {layout, test};
})();
