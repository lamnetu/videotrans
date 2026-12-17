files = ["a.mp4", "notes.txt", "b.mkv", "x.mp4", "vid.mov"]
exts = (".mp4", ".mkv", ".mov")

n = []
for item in files:
    if item.endswith(exts):
        n.append(item)

print(f"Найдено {len(n)}")
print(f"Найдено {n}")