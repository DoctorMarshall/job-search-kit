"""'Annual Report' CV design shared by generate_cv.py and the cover-letter builder.

CSS: annual-report.css (base) + EXTRA_CSS below. MEASURE is injected into a copy of the page so headless
Chrome reports the free space above the footer/consent on each page in document.title.
"""
import os

CSS = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "annual-report.css")).read()
EXTRA_CSS = """
.consent { position: absolute; left: 16mm; right: 16mm; bottom: 14mm; font-size: 6.6pt; line-height: 1.45; color: var(--mute); }
.when.now { color: var(--navy); }
.page2 section + section { margin-top: 4.6mm; } .page2 .strip2 { margin-bottom: 6mm; }
.page1 .head { margin: 5.5mm 0 5mm; } .page1 .stats { margin-bottom: 5.5mm; } .page1 section + section { margin-top: 5mm; } li { margin-bottom: .8mm; }
.page2 td { padding: 1.5mm 0 1.6mm; } .page2 td.k { padding-top: 1.75mm; }
.page2 .row { padding: 2.1mm 0 2.3mm; }
h3 .stack { font-weight: 400; font-size: 8.5pt; color: var(--mute); margin-left: 2mm; }
.row .flat { font-size: 9.2pt; }
.page1 .content { display: flex; flex-direction: column; } .page1 .strip { order: -1; }   /* visual order only: the strip still extracts first in pdftotext (accepted, see TL review F12) */
"""

MEASURE = r"""<script>
document.fonts.ready.then(()=>{setTimeout(()=>{const out=[];const mm=v=>(v/3.7795).toFixed(1);
document.querySelectorAll('.page').forEach((p,i)=>{const c=p.querySelector('.content');let maxB=0;
c.querySelectorAll('*').forEach(el=>{const r=el.getBoundingClientRect();if(r.height>0)maxB=Math.max(maxB,r.bottom);});
const lim=(p.querySelector('.consent')||p.querySelector('.foot')).getBoundingClientRect().top;
let lone=0;p.querySelectorAll('li,p,td').forEach(el=>{const g=document.createRange();g.selectNodeContents(el);const rs=[...g.getClientRects()];if(rs.length>1&&rs[rs.length-1].width<28)lone++;});
out.push(`p${i+1} free=${mm(lim-maxB)}mm lonely=${lone}`);});
document.title=out.join(' | ');},300)});</script></body>"""
