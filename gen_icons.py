from PIL import Image, ImageDraw

BG = (11, 14, 20, 255)      # #0B0E14
ACCENT = (143, 217, 232, 255)  # #8FD9E8
ACCENT_DIM = (76, 124, 134, 255)  # #4C7C86


def draw_mark(size, padding_ratio, rounded=True):
    img = Image.new("RGBA", (size, size), BG)
    draw = ImageDraw.Draw(img)

    if rounded:
        radius = int(size * 0.22)
        mask = Image.new("L", (size, size), 0)
        mdraw = ImageDraw.Draw(mask)
        mdraw.rounded_rectangle([0, 0, size, size], radius=radius, fill=255)
        bg_layer = Image.new("RGBA", (size, size), BG)
        img = Image.composite(bg_layer, Image.new("RGBA", (size, size), (0, 0, 0, 0)), mask)
        draw = ImageDraw.Draw(img)

    pad = int(size * padding_ratio)
    cx = size // 2
    top = pad
    bottom = size - pad

    # Seam central (la línea del espejo)
    seam_w = max(2, int(size * 0.035))
    draw.rectangle([cx - seam_w // 2, top, cx + seam_w // 2, bottom], fill=ACCENT)

    # Dos triángulos "reflejándose" hacia el seam, arriba y abajo
    tri_h = int((bottom - top) * 0.30)
    tri_w = int((bottom - top) * 0.22)
    gap = int(size * 0.05)

    # Triángulo superior apuntando hacia abajo (hacia el seam)
    draw.polygon(
        [
            (cx - tri_w, top),
            (cx + tri_w, top),
            (cx, top + tri_h),
        ],
        fill=ACCENT_DIM,
    )
    # Triángulo inferior apuntando hacia arriba (hacia el seam), como reflejo
    draw.polygon(
        [
            (cx - tri_w, bottom),
            (cx + tri_w, bottom),
            (cx, bottom - tri_h),
        ],
        fill=ACCENT_DIM,
    )

    return img


def save(img, path):
    img.save(path)
    print("guardado:", path, img.size)


if __name__ == "__main__":
    save(draw_mark(192, 0.16), "icons/icon-192.png")
    save(draw_mark(512, 0.16), "icons/icon-512.png")
    # Maskable: más padding porque el SO puede recortar hasta un 20% del borde
    save(draw_mark(512, 0.26), "icons/icon-512-maskable.png")
    # Apple touch icon: sin transparencia, fondo sólido, sin esquinas redondeadas (iOS las aplica)
    save(draw_mark(180, 0.18, rounded=False), "icons/apple-touch-icon-180.png")
    save(draw_mark(48, 0.14), "icons/favicon-48.png")
