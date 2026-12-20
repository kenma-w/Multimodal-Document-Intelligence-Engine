import argparse
import math
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parent.parent


def text_page(pdf, title, lines):
    page = pdf.new_page()
    page.insert_text((50, 60), title, fontsize=21)
    for index, line in enumerate(lines):
        page.insert_text((50, 120 + index * 42), line, fontsize=14)
    return page


def native(path):
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((50, 60), "Division review", fontsize=21)
        page.insert_textbox(pymupdf.Rect(50, 110, 270, 310),
            "NORTH DIVISION\nNorth expanded online sales.\nThe online team serves rural customers.\nDigital orders grew during the year.", fontsize=13)
        page.insert_textbox(pymupdf.Rect(320, 110, 550, 310),
            "SOUTH DIVISION\nSouth opened 7 retail stores.\nThe retail team serves city customers.\nStore visits grew during the year.", fontsize=13)
        text_page(pdf, "Returns policy", ["Refund requests are accepted within 14 days of delivery.", "Items must be unused and accompanied by the original receipt."])
        pdf.save(path)


def scan(path):
    with pymupdf.open() as original:
        page = text_page(original, "INVOICE", ["Vendor: Aster Supplies", "Invoice number: INV-2042", "Total amount: INR 4500", "Quantity: 12 items"])
        image = page.get_pixmap(matrix=pymupdf.Matrix(2, 2)).tobytes("png")
    with pymupdf.open() as pdf:
        pdf.new_page().insert_image(pymupdf.Rect(0, 0, 595, 842), stream=image)
        pdf.save(path)


def tables(path):
    with pymupdf.open() as pdf:
        page = text_page(pdf, "Regional sales", ["Sales figures are in USD."])
        page.insert_htmlbox(pymupdf.Rect(50, 200, 540, 520),
            '<table><tr><th rowspan="2">Region</th><th colspan="2">Sales (USD)</th></tr>'
            '<tr><th>2024</th><th>2025</th></tr><tr><td>North</td><td>100</td><td>120</td></tr>'
            '<tr><td>South</td><td>70</td><td>90</td></tr></table>', css=TABLE_CSS)
        for num, region, value in [(2, "East", 120), (3, "West", 300)]:
            page = pdf.new_page()
            page.insert_text((50, 60 if num == 2 else 190), "Regional revenue: continued table" if num == 2 else "Regional revenue: continued", fontsize=15)
            top = 640 if num == 2 else 25
            page.insert_htmlbox(pymupdf.Rect(50, top, 540, 830 if num == 2 else 175),
                f'<table><tr><th>Region</th><th>Revenue (USD)</th></tr><tr><td>{region}</td><td>{value}</td></tr></table>', css=TABLE_CSS)
        pdf.save(path)


TABLE_CSS = 'table {border-collapse:collapse;width:100%;font-size:18px;} td,th {border:1px solid black;padding:14px;}'


def charts(path):
    blue, green = (0.20, 0.43, 0.75), (0.17, 0.62, 0.48)
    with pymupdf.open() as pdf:
        page = text_page(pdf, "Quarterly revenue", ["Revenue in USD million"])
        page.draw_line((80, 155), (80, 440)); page.draw_line((80, 440), (525, 440))
        for index, value in enumerate([10, 20, 15, 30]):
            x, top = 115 + index * 100, 440 - value * 8
            page.draw_rect(pymupdf.Rect(x, top, x + 45, 440), fill=blue)
            page.insert_text((x + 12, top - 8), str(value), fontsize=14)
            page.insert_text((x + 10, 465), f"Q{index + 1}", fontsize=13)
        page = text_page(pdf, "Annual revenue trend", ["Revenue in USD million"])
        page.draw_line((70, 160), (70, 440)); page.draw_line((70, 440), (535, 440))
        points = [(95 + i * 100, 440 - value * 8) for i, value in enumerate([10, 15, 20, 25, 30])]
        page.draw_polyline(points, color=blue, width=2)
        for year, value, point in zip(range(2020, 2025), [10, 15, 20, 25, 30], points):
            page.draw_circle(point, 4, fill=blue)
            page.insert_text((point[0] - 8, point[1] - 12), str(value), fontsize=13)
            page.insert_text((point[0] - 16, 465), str(year), fontsize=12)
        page = pdf.new_page()
        page.insert_text((50, 60), "Sales share by category", fontsize=21)
        center, radius, angle = (295, 330), 150, -90
        for name, value, color in [("Hardware", 45, blue), ("Software", 35, green), ("Services", 20, (0.88, 0.64, 0.22))]:
            end = angle + value * 3.6
            vertices = [center] + [(center[0] + radius * math.cos(math.radians(a)), center[1] + radius * math.sin(math.radians(a))) for a in range(round(angle), round(end) + 1)] + [center]
            page.draw_polyline(vertices, closePath=True, color=(1, 1, 1), fill=color)
            middle = math.radians((angle + end) / 2)
            x, y = center[0] + 85 * math.cos(middle) - 35, center[1] + 85 * math.sin(middle)
            page.insert_text((x, y), f"{name}\n{value}%", fontsize=12, color=(1, 1, 1))
            angle = end
        page = text_page(pdf, "Grouped quarterly output", ["Blue: Series A    Green: Series B", "Output in units"])
        page.draw_line((80, 220), (80, 500)); page.draw_line((80, 500), (520, 500))
        for i, (a, b) in enumerate([(10, 12), (18, 24), (20, 22)]):
            for offset, value, color in [(0, a, blue), (38, b, green)]:
                x, top = 110 + i * 135 + offset, 500 - value * 9
                page.draw_rect(pymupdf.Rect(x, top, x + 30, 500), fill=color)
                page.insert_text((x + 3, top - 7), str(value), fontsize=12)
            page.insert_text((125 + i * 135, 525), f"Q{i + 1}", fontsize=13)
        pdf.save(path)


def flow(page, labels):
    for i, label in enumerate(labels):
        x = 35 + i * 190
        page.draw_rect(pymupdf.Rect(x, 180, x + 140, 250))
        page.insert_textbox(pymupdf.Rect(x + 8, 193, x + 132, 245), label, fontsize=15, align=1)
        if i < len(labels) - 1:
            page.draw_line((x + 140, 215), (x + 190, 215))
            page.draw_polyline([(x + 181, 208), (x + 190, 215), (x + 181, 222)])


def diagrams(path):
    with pymupdf.open() as pdf:
        page = pdf.new_page(); page.insert_text((40, 60), "Request architecture", fontsize=21)
        flow(page, ["Client", "Gateway", "Database"])
        page = pdf.new_page(); page.insert_text((40, 60), "Order processing", fontsize=21)
        flow(page, ["Authenticate", "Validate order", "Send receipt"])
        page = pdf.new_page(); page.insert_text((40, 60), "Labelled water system", fontsize=21)
        flow(page, ["Reservoir", "Pump", "Filter"])
        pdf.save(path)


def finance(path):
    with pymupdf.open() as pdf:
        text_page(pdf, "Annual revenue", ["Revenue in 2024 was INR 100 million.", "Revenue in 2025 was INR 120 million."])
        text_page(pdf, "Operating expenses", ["Operating expenses in 2025 were INR 80 million.", "The expense total covers the full reporting year."])
        text_page(pdf, "Regional operations", ["North East revenue was INR 12 million.", "North West revenue was INR 18 million.", "Total operating stores: 4."])
        pdf.save(path)


GENERATORS = {"eval_native.pdf": native, "eval_scan.pdf": scan, "eval_tables.pdf": tables,
              "eval_charts.pdf": charts, "eval_diagrams.pdf": diagrams, "eval_finance.pdf": finance}


def generate(output):
    output.mkdir(parents=True, exist_ok=True)
    for name, make in GENERATORS.items():
        path = output / name
        if not path.exists():
            make(path)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "data" / "evaluation")
    print(generate(parser.parse_args().output))
