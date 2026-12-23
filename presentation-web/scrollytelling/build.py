from pathlib import Path
r=Path(__file__).resolve().parent
read=lambda n:(r/n).read_text(encoding='utf-8')
s=read('index.html').replace('<link rel="stylesheet" href="style.css">','<style>'+read('style.css')+'</style>')
for name in ('slides.js','app.js','scenes.js','bridges.js','presenter.js','sentences.js'):
    s=s.replace('<script src="'+name+'"></script>','<script>'+read(name)+'</script>')
(r/'offline.html').write_text(s,encoding='utf-8')
