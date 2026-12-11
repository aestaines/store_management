"""EAN-13 helpers and a small SVG renderer for printable barcode labels."""
L_CODES = ["0001101", "0011001", "0010011", "0111101", "0100011", "0110001", "0101111", "0111011", "0110111", "0001011"]
G_CODES = ["0100111", "0110011", "0011011", "0100001", "0011101", "0111001", "0000101", "0010001", "0001001", "0010111"]
R_CODES = ["1110010", "1100110", "1101100", "1000010", "1011100", "1001110", "1010000", "1000100", "1001000", "1110100"]
PARITY = ["LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG", "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL"]


def check_digit(first12):
    total = sum(int(ch) * (3 if i % 2 else 1) for i, ch in enumerate(first12))
    return str((10 - total % 10) % 10)


def is_valid_ean13(code):
    return len(code) == 13 and code.isdigit() and check_digit(code[:12]) == code[12]


def encode(code):
    """Return the 95-module bit string for a valid EAN-13 code."""
    if not is_valid_ean13(code):
        raise ValueError("Not a valid EAN-13 code.")
    parity = PARITY[int(code[0])]
    bits = "101"
    for i, ch in enumerate(code[1:7]):
        bits += (L_CODES if parity[i] == "L" else G_CODES)[int(ch)]
    bits += "01010"
    for ch in code[7:]:
        bits += R_CODES[int(ch)]
    return bits + "101"


def svg(code, module_width=2, height=60):
    bits = encode(code)
    quiet = 9 * module_width
    width = len(bits) * module_width + 2 * quiet
    rects, i = [], 0
    while i < len(bits):
        if bits[i] == "1":
            j = i
            while j < len(bits) and bits[j] == "1":
                j += 1
            rects.append(f'<rect x="{quiet + i * module_width}" y="0" width="{(j - i) * module_width}" height="{height}"/>')
            i = j
        else:
            i += 1
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height + 18}" width="{width}" '
        f'height="{height + 18}" role="img" aria-label="Barcode {code}"><rect width="100%" height="100%" fill="#fff"/>'
        f'<g fill="#000">{"".join(rects)}</g>'
        f'<text x="{width / 2}" y="{height + 14}" text-anchor="middle" font-family="monospace" font-size="13">{code}</text></svg>'
    )
