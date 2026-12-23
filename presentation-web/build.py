from pathlib import Path
root = Path(__file__).resolve().parent
def read(name):
    return (root / name).read_text(encoding="utf-8")
page = read("index.html")
page = page.replace('<link rel="stylesheet" href="style.css">', "<style>"+read("style.css")+"</style>")
page = page.replace('<script src="slides.js"></script><script src="app.js"></script>', "<script>"+read("slides.js")+read("app.js")+"</script>")
(root / "offline.html").write_text(page, encoding="utf-8")
