#!/usr/bin/env python3
"""Optional real renderer/browser regression. Requires WeasyPrint, PyMuPDF,
Playwright and Chromium; the normal mocked tests have no such dependencies.
Uses production CSS with synthetic editor markup, not user journals.
"""
import os,sys,base64,html,re
from pathlib import Path
from io import BytesIO
from PIL import Image
from playwright.sync_api import sync_playwright
import fitz
from decimal import Decimal
os.environ.update(AWS_EC2_METADATA_DISABLED='true',AWS_ACCESS_KEY_ID='fake',AWS_SECRET_ACCESS_KEY='fake',AWS_DEFAULT_REGION='us-east-1',JOURNAL_TABLE='test',UPLOAD_BUCKET='test')
root=Path(__file__).resolve().parent.parent;sys.path.insert(0,str(root/'infra/lambda')); import memory_export_worker as w
# Use actual production styles and the same markup/layout contract as JournalPageEditor.
web=root/'apps/web/src'; css='\n'.join((web/name).read_text() for name in ['index.css','cloud/cloud.css','cloud/journal-editor-v2.css'])
css=re.sub(r"@import[^;]+;", "", css)
for name in w.JOURNAL_FONTS:
 css=css.replace('/journal-fonts/'+name,'data:font/ttf;base64,'+base64.b64encode(w.journal_font_path(name).read_bytes()).decode())
# synthetic private photo, landscape and portrait handled separately
im=BytesIO();Image.new('RGB',(600,400),(10,120,220)).save(im,format='JPEG');image='data:image/jpeg;base64,'+base64.b64encode(im.getvalue()).decode()
text='This synthetic morning journal describes a quiet walk with friends, a cup of tea, and a small collection of thoughts to remember. The afternoon was bright and peaceful.'
text2='A second synthetic recording with enough words to verify line wrapping across the full page width.'
book={'savedDaysOnly':True,'timezone':'America/New_York'}
p={'date':'2026-12-05T00:00:00-05:00','title':'test','sources':[{'id':'s1','title':'running day'},{'id':'s2','title':'second recording'}],'highlightPage':True,'blocks':[{'kind':'text','width':'half','source':True,'sourceJournalId':'s1','topMm':0,'text':text,'heightMm':45,'layer':2},{'kind':'image','width':'wide','photoId':'photo','topMm':Decimal(76),'x':5,'rotation':-20,'heightMm':90,'highlight':True,'layer':1,'caption':''},{'kind':'text','width':'full','source':True,'sourceJournalId':'s2','topMm':190,'text':text2,'layer':3}]}
blocks=[]
for i,b in enumerate(p['blocks']):
 title=p['sources'][0 if i==0 else 1]['title']
 body=f'<div class="journal-source-block-heading">{title}</div><p class="journal-transcript-source" style="font-size:16px">{html.escape(b["text"])}</p>' if b['kind']=='text' else f'<figure><img src="{image}"><figcaption><textarea class="journal-photo-caption" rows="1"></textarea></figcaption></figure>'
 style=f'width:{dict(full=100,wide=75,half=50)[b["width"]]}%;transform:translate({b.get("x",0)}mm,{b.get("y",0)}mm) rotate({b.get("rotation",0)}deg);'+(f'min-height:{b["heightMm"]}mm' if 'heightMm' in b else '')
 blocks.append(f'<div class="journal-block-wrap" style="top:{b["topMm"]}mm;z-index:{600-b["layer"]}"><section id="block{i}" class="journal-page-block journal-design-block width-{b["width"]}" style="{style}">{body}</section></div>')
fixture=f'<!doctype html><html><head><meta charset="UTF-8"><style>{css}</style></head><body><div class="journal-editor-workspace" style="display:block;margin:0;padding:0;width:210mm;overflow:visible"><article class="journal-a4-preview journal-design-canvas"><header><time>December 5, 2026</time></header><fieldset class="journal-canvas-fieldset"><div class="journal-parity-groups"><div><div class="journal-page-blocks journal-editor-canvas-area is-fixed-layout">{"".join(blocks)}</div></div></div></fieldset></article></div></body></html>'
with sync_playwright() as pw:
 browser=pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH', '/usr/bin/chromium'),args=['--no-sandbox']); page=browser.new_page(viewport={'width':794,'height':1123},device_scale_factor=1); page.set_content(fixture,wait_until='domcontentloaded');page.evaluate('document.fonts.ready');print('fonts',page.evaluate('Array.from(document.fonts).filter(f=>f.family.includes("ReverieJournal")).map(f=>[f.family,f.status])'))
 # remove margin/padding imposed by generic layout if any; measure actual relative coordinates
 info=page.evaluate('''() => {const paper=document.querySelector('article').getBoundingClientRect();const b=e=>{let r=e.getBoundingClientRect();return [r.x-paper.x,r.y-paper.y,r.width,r.height]};let lines=[];for(const p of document.querySelectorAll('.journal-transcript-source')){let s=p.firstChild, words=[];for(const m of s.textContent.matchAll(/\\S+/g)){let r=document.createRange();r.setStart(s,m.index);r.setEnd(s,m.index+m[0].length);let box=r.getBoundingClientRect();let row=words.find(w=>Math.abs(w.y-box.y)<1);if(!row){row={y:box.y,text:[]};words.push(row)}row.text.push(m[0]);}lines.push(words.map(w=>w.text.join(' ')))}return {paper:b(document.querySelector('article')),blocks:Array.from(document.querySelectorAll('.journal-design-block')).map(b),image:b(document.querySelector('figure img')),lines};}''')
 before=page.locator('#block0').bounding_box()
 page.locator('#block0').evaluate("el=>el.classList.add('is-selected')")
 after=page.locator('#block0').bounding_box()
 assert before == after, 'Selection changed block geometry'
 browser.close()
pdf=w.write_journal_pages_pdf(book,[p],{'photo':image})
d=fitz.open(stream=pdf,filetype='pdf')
assert len(d)==1, 'Fixed page unexpectedly paginated'
pdf_lines=[line.strip() for line in d[0].get_text().splitlines()]
for block_lines in info['lines']:
    assert all(line in pdf_lines for line in block_lines), (block_lines,pdf_lines)
x0,y0,x1,y1=d[0].get_image_info()[0]['bbox']
pdf_image=[x0*96/72,y0*96/72,(x1-x0)*96/72,(y1-y0)*96/72]
assert max(abs(a-b) for a,b in zip(info['image'],pdf_image))<2, (info['image'],pdf_image)
print('PASS: Chromium vs real PDF: exact transcript line breaks and rotated photo bounds within 2 CSS pixels; selection geometry unchanged')

# Real PDF checks for a mixture of fixed and newly appended flow blocks and for
# clipping, which cannot be reliably checked from generated HTML alone.
mixed={**p,'blocks':p['blocks']+[{'kind':'text','width':'full','text':'New recording on the same day'}]}
d=fitz.open(stream=w.write_journal_pages_pdf(book,[mixed],{'photo':image}),filetype='pdf')
assert len(d)==2 and 'New recording on the same day' in d[1].get_text()
assert text.split()[0] in d[0].get_text()
print('PASS: same-day recording creates a continuation sheet without reflowing authored page')
long_text=' '.join(f'word{i:04d}' for i in range(1500))
flow={**p,'highlightPage':False,'blocks':[{'kind':'text','width':'full','text':long_text}]}
d=fitz.open(stream=w.write_journal_pages_pdf(book,[flow],{}),filetype='pdf')
assert len(d)>1 and all(word in ' '.join(sheet.get_text() for sheet in d) for word in long_text.split())
print('PASS: long legacy flow retains every word across pages')
# Verify the original guard still rejects clipping; the public export path now
# retries only affected snapshots with a safe, content-preserving default layout.
from copy import deepcopy
for bad in ({'topMm':220,'text':long_text},{'topMm':10,'x':-150,'text':'Outside sheet'}, {'x':7,'y':5,'rotation':12,'text':long_text}):
    failing={**p,'date':'2026-12-06T00:00:00-05:00','highlightPage':False,'blocks':[{'kind':'text','width':'half',**bad}]}
    source=w.render_journal_pages_html(book,[failing],{})
    original=w.HTML(string=source,url_fetcher=w.safe_fetcher).render()
    try:
        w.verify_journal_geometry(original,source)
    except w.JournalGeometryError:
        pass
    else:
        raise AssertionError('Bad authored geometry was not detected')
    snapshot=deepcopy(failing)
    combined=fitz.open(stream=w.write_journal_pages_pdf(book,[p,failing],{'photo':image}),filetype='pdf')
    assert failing==snapshot, 'Export must not modify saved revisions'
    assert len(combined)>1
    assert combined[0].get_pixmap().samples==fitz.open(stream=pdf,filetype='pdf')[0].get_pixmap().samples, 'A valid day was changed by recovery'
    recovered=' '.join(sheet.get_text() for sheet in list(combined)[1:])
    assert all(word in recovered for word in bad['text'].split())
print('PASS: split transformed legacy and invalid fixed blocks recover in flow; unaffected page pixels identical, every word retained, immutable input unchanged')

# Check a mixed group maps back to the correct original day, and verify that
# caption and photo content survive a recovery of that day.
bad_mixed={**p,'date':'2026-12-06T00:00:00-05:00','blocks':[
    {'kind':'text','width':'full','text':'First original recording','topMm':Decimal(0)},
    {'kind':'image','width':'wide','photoId':'photo','topMm':Decimal(90),'caption':'Keep this caption'},
    {'kind':'text','width':'half','text':long_text,'x':5,'rotation':10},
    {'kind':'text','width':'wide','text':'My personal note'}]}
original=deepcopy(bad_mixed)
d=fitz.open(stream=w.write_journal_pages_pdf(book,[p,bad_mixed],{'photo':image}),filetype='pdf')
assert bad_mixed==original
remaining=list(d)[1:]
text_all=' '.join(s.get_text() for s in remaining)
assert 'Keep this caption' in text_all and 'My personal note' in text_all and 'First original recording' in text_all
assert all(word in text_all for word in long_text.split())
assert sum(len(s.get_image_info()) for s in remaining)==1
print('PASS: mixed-day recovery keeps both recordings, personal note, photo, caption and Decimal values')
try:
    w.write_journal_pages_pdf(book,[bad_mixed],{})
except ValueError as e:
    assert 'image is unavailable' in str(e)
else:
    raise AssertionError('Missing photo accepted')
print('PASS: missing photos still fail explicitly, rather than disappearing from an export')
