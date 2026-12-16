"""One adapter per training source. Each module has:

SOURCE      what ml.source records (id, name, url, licence, allowed_use, attribution)
original()  fetches and checks the source's file, returns (path, name, url)
rows(path)  returns (table name, [row dict, ...]); pipeline.py validates them (rows.py)
"""
