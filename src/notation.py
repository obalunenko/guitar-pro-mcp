"""Paginate alphaTab's trusted, locally generated SVG systems as vector PDF."""
import json
from pathlib import Path
import re
import subprocess
from xml.etree import ElementTree

from fontTools.pens.basePen import BasePen
from fontTools.svgLib.path import parse_path
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure
from matplotlib.patches import Rectangle, Circle, PathPatch
from matplotlib.path import Path as Curve
from matplotlib.transforms import Affine2D
from matplotlib.font_manager import FontProperties

BACKEND = Path(__file__).parent / 'gp_backend'
FONT = BACKEND / 'node_modules/@coderline/alphatab/dist/font/Bravura.otf'


class Pen(BasePen):
    def __init__(self):
        super().__init__(None)
        self.points = []
        self.codes = []

    def add(self, code, *points):
        self.codes.extend([code] * len(points))
        self.points.extend(points)

    def _moveTo(self, p):
        self.add(Curve.MOVETO, p)

    def _lineTo(self, p):
        self.add(Curve.LINETO, p)

    def _curveToOne(self, *points):
        self.add(Curve.CURVE4, *points)

    def _qCurveToOne(self, *points):
        self.add(Curve.CURVE3, *points)

    def _closePath(self):
        self.add(Curve.CLOSEPOLY, (0, 0))


def draw(ax, node, transform, music=False, angle=0):
    tag = node.tag.rsplit('}', 1)[-1]
    attrs = node.attrib
    style = attrs.get('style', '')
    scale = ax.figure.get_figwidth() * 72 / 1000
    local = Affine2D()
    for op, args in reversed(re.findall(r'(translate|rotate|scale)\(([^)]+)\)', attrs.get('transform', ''))):
        values = list(map(float, args.replace(',', ' ').split()))
        if op == 'translate':
            local.translate(*values)
        elif op == 'rotate':
            angle -= values[0]
            local.rotate_deg(values[0])
        else:
            local.scale(*values)
    trans = local + transform
    fill = 'none' if 'fill: none' in style else attrs.get('fill', '#16191c')
    stroke = attrs.get('stroke', 'none')
    x, y = float(attrs.get('x', 0)), float(attrs.get('y', 0))
    if tag in ('g', 'svg'):
        for child in node:
            draw(ax, child, trans, music or attrs.get('class') == 'at', angle)
        return
    if tag == 'text':
        size = re.search(r'([\d.]+)px', style)
        points = (float(size[1]) if size else 34) * scale
        if percent := re.search(r'([\d.]+)%', style):
            points *= float(percent[1]) / 100
        font = FontProperties(fname=str(FONT)) if music else FontProperties(
            family='DejaVu Serif' if 'Georgia' in style else 'DejaVu Sans',
            style='italic' if 'italic' in style else 'normal',
            weight='bold' if 'bold' in style else 'normal')
        ax.text(x, y, ''.join(node.itertext()), transform=trans, fontproperties=font,
                fontsize=points, color=fill, rotation=angle,
                ha={'middle':'center','end':'right'}.get(attrs.get('text-anchor'), 'left'),
                va='top' if 'hanging' in style else 'center' if 'middle' in style else 'baseline')
        return
    if tag == 'rect':
        patch = Rectangle((x,y), float(attrs['width']), float(attrs['height']))
    elif tag == 'circle':
        patch = Circle((float(attrs['cx']),float(attrs['cy'])),float(attrs['r']))
    elif tag == 'path':
        pen = Pen()
        parse_path(attrs['d'], pen)
        if not pen.codes:
            return
        patch = PathPatch(Curve(pen.points, pen.codes))
    else:
        raise ValueError('Unsupported notation element: ' + tag)
    patch.set(transform=trans, facecolor=fill, edgecolor=stroke,
              linewidth=scale * float(attrs.get('stroke-width', 1)))
    ax.add_patch(patch)


def pdf(source, track, path):
    data = subprocess.check_output(['node', str(BACKEND/'notation.mjs'), str(Path(source).resolve()),
                                    str(track)], timeout=90)
    fragments = json.loads(data)
    if not fragments:
        raise ValueError('No notation to print')
    with PdfPages(path) as doc:
        fig = None
        top = 40
        for height, svg in fragments:
            if height > 1330:
                raise ValueError('System too tall for A4')
            if fig is None or top + height > 1370:
                if fig is not None:
                    doc.savefig(fig)
                fig = Figure(figsize=(8.27,11.69))
                ax = fig.add_axes([0,0,1,1], xlim=(0,1000), ylim=(1414,0))
                ax.axis('off')
                top = 40
            draw(ax, ElementTree.fromstring(svg), Affine2D().translate(0,top) + ax.transData)
            top += height
        doc.savefig(fig)
