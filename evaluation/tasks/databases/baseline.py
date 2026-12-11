import sqlite3


def solve(data):
    connection = sqlite3.connect(":memory:")
    try:
        connection.execute("CREATE TABLE records (region TEXT, amount INTEGER)")
        connection.executemany("INSERT INTO records VALUES (?, ?)", data["rows"])
        return [
            [
                region,
                connection.execute(
                    "SELECT COALESCE(SUM(amount), 0) FROM records WHERE region = ?",
                    (region,),
                ).fetchone()[0],
            ]
            for region in data["regions"]
        ]
    finally:
        connection.close()
