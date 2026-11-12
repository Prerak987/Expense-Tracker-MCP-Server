from fastmcp import FastMCP
import os
import aiosqlite  # Changed: sqlite3 → aiosqlite
import tempfile

# Use temporary directory which should be writable
TEMP_DIR = tempfile.gettempdir()
DB_PATH = os.path.join(TEMP_DIR, "expenses.db")
CATEGORIES_PATH = os.path.join(os.path.dirname(__file__), "categories.json")

print(f"Database path: {DB_PATH}")

mcp = FastMCP("ExpenseTracker")


def init_db():  # Keep as sync for initialization
    try:
        # Use synchronous sqlite3 just for initialization
        import sqlite3
        with sqlite3.connect(DB_PATH) as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("""
                CREATE TABLE IF NOT EXISTS expenses(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    date TEXT NOT NULL,
                    amount REAL NOT NULL,
                    category TEXT NOT NULL,
                    subcategory TEXT DEFAULT '',
                    note TEXT DEFAULT ''
                )
            """)
            # Test write access
            c.execute("INSERT OR IGNORE INTO expenses(date, amount, category) VALUES ('2000-01-01', 0, 'test')")
            c.execute("DELETE FROM expenses WHERE category = 'test'")
            print("Database initialized successfully with write access")
    except Exception as e:
        print(f"Database initialization error: {e}")
        raise


# Initialize database synchronously at module load
init_db()


@mcp.tool()
async def add_expense(date, amount, category, subcategory="", note=""):  # Changed: added async
    '''Add a new expense entry to the database.'''
    try:
        async with aiosqlite.connect(DB_PATH) as c:  # Changed: added async
            cur = await c.execute(  # Changed: added await
                "INSERT INTO expenses(date, amount, category, subcategory, note) VALUES (?,?,?,?,?)",
                (date, amount, category, subcategory, note)
            )
            expense_id = cur.lastrowid
            await c.commit()  # Changed: added await
            return {"status": "success", "id": expense_id, "message": "Expense added successfully"}
    except Exception as e:  # Changed: simplified exception handling
        if "readonly" in str(e).lower():
            return {"status": "error", "message": "Database is in read-only mode. Check file permissions."}
        return {"status": "error", "message": f"Database error: {str(e)}"}


@mcp.tool()
async def list_expenses(start_date, end_date):  # Changed: added async
    '''List expense entries within an inclusive date range.'''
    try:
        async with aiosqlite.connect(DB_PATH) as c:  # Changed: added async
            cur = await c.execute(  # Changed: added await
                """
                SELECT id, date, amount, category, subcategory, note
                FROM expenses
                WHERE date BETWEEN ? AND ?
                ORDER BY date DESC, id DESC
                """,
                (start_date, end_date)
            )
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, r)) for r in await cur.fetchall()]  # Changed: added await
    except Exception as e:
        return {"status": "error", "message": f"Error listing expenses: {str(e)}"}


@mcp.tool()
async def summarize(start_date, end_date, category=None):  # Changed: added async
    '''Summarize expenses by category within an inclusive date range.'''
    try:
        async with aiosqlite.connect(DB_PATH) as c:  # Changed: added async
            query = """
                SELECT category, SUM(amount) AS total_amount, COUNT(*) as count
                FROM expenses
                WHERE date BETWEEN ? AND ?
            """
            params = [start_date, end_date]

            if category:
                query += " AND category = ?"
                params.append(category)

            query += " GROUP BY category ORDER BY total_amount DESC"

            cur = await c.execute(query, params)  # Changed: added await
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, r)) for r in await cur.fetchall()]  # Changed: added await
    except Exception as e:
        return {"status": "error", "message": f"Error summarizing expenses: {str(e)}"}

#UPDATE EXPENSE
@mcp.tool()
async def update_expense(
    expense_id: int,
    date: str = None,
    amount: float = None,
    category: str = None,
    subcategory: str = None,
    note: str = None
):
    """Update an existing expense. Only provided fields are updated."""

    try:
        fields = {
            "date": date,
            "amount": amount,
            "category": category,
            "subcategory": subcategory,
            "note": note
        }

        updates = []
        values = []

        for key, value in fields.items():
            if value is not None:
                updates.append(f"{key} = ?")
                values.append(value)

        if not updates:
            return {
                "status": "error",
                "message": "No fields provided for update"
            }

        values.append(expense_id)

        async with aiosqlite.connect(DB_PATH) as c:

            cur = await c.execute(
                f"""
                UPDATE expenses
                SET {', '.join(updates)}
                WHERE id = ?
                """,
                values
            )

            await c.commit()

            if cur.rowcount == 0:
                return {
                    "status": "error",
                    "message": "Expense not found"
                }

            return {
                "status": "success",
                "message": "Expense updated successfully",
                "expense_id": expense_id
            }

    except Exception as e:
        return {
            "status": "error",
            "message": str(e)
        }


# DELETE EXPENSE
@mcp.tool()
async def delete_expense(expense_id: int):
    """Delete an expense using its ID."""

    try:
        async with aiosqlite.connect(DB_PATH) as c:

            cur = await c.execute(
                "DELETE FROM expenses WHERE id = ?",
                (expense_id,)
            )

            await c.commit()

            if cur.rowcount == 0:
                return {
                    "status": "error",
                    "message": "Expense not found"
                }

            return {
                "status": "success",
                "message": "Expense deleted successfully",
                "expense_id": expense_id
            }

    except Exception as e:
        return {
            "status": "error",
            "message": str(e)
        }


# SEARCH EXPENSES
@mcp.tool()
async def search_expenses(keyword: str):
    """Search expenses by category, subcategory or note."""

    try:
        search = f"%{keyword}%"

        async with aiosqlite.connect(DB_PATH) as c:

            c.row_factory = aiosqlite.Row

            cur = await c.execute(
                """
                SELECT *
                FROM expenses
                WHERE category LIKE ?
                   OR subcategory LIKE ?
                   OR note LIKE ?
                ORDER BY date DESC, id DESC
                """,
                (search, search, search)
            )

            rows = await cur.fetchall()

            return {
                "status": "success",
                "count": len(rows),
                "expenses": [dict(row) for row in rows]
            }

    except Exception as e:
        return {
            "status": "error",
            "message": str(e)
        }


# MONTHLY SUMMARY
@mcp.tool()
async def monthly_summary(year: int, month: int):
    """Get monthly total expenses, average and transaction count."""

    try:
        if month < 1 or month > 12:
            return {
                "status": "error",
                "message": "Month must be between 1 and 12"
            }

        if year < 1:
            return {
                "status": "error",
                "message": "Invalid year"
            }

        month_str = f"{year}-{month:02d}"

        async with aiosqlite.connect(DB_PATH) as c:

            cur = await c.execute(
                """
                SELECT
                    COALESCE(SUM(amount), 0) AS total_expense,
                    COALESCE(AVG(amount), 0) AS average_expense,
                    COUNT(*) AS total_transactions
                FROM expenses
                WHERE substr(date, 1, 7) = ?
                """,
                (month_str,)
            )

            row = await cur.fetchone()

            return {
                "month": month_str,
                "total_expense": row[0],
                "average_expense": round(row[1], 2),
                "total_transactions": row[2]
            }

    except Exception as e:
        return {
            "status": "error",
            "message": str(e)
        }


# HIGHEST EXPENSE
@mcp.tool()
async def highest_expense(start_date: str, end_date: str):
    """Find the highest expense within a given date range."""

    try:
        async with aiosqlite.connect(DB_PATH) as c:

            c.row_factory = aiosqlite.Row

            cur = await c.execute(
                """
                SELECT *
                FROM expenses
                WHERE date BETWEEN ? AND ?
                ORDER BY amount DESC, id DESC
                LIMIT 1
                """,
                (start_date, end_date)
            )

            row = await cur.fetchone()

            if row is None:
                return {
                    "status": "success",
                    "message": "No expenses found in this date range"
                }

            return {
                "status": "success",
                "highest_expense": dict(row)
            }

    except Exception as e:
        return {
            "status": "error",
            "message": str(e)
        }


# SET MONTHLY BUDGET
@mcp.tool()
async def set_budget(
    category: str,
    month: str,
    budget_amount: float
):
    """
    Set or update a monthly budget for a category.
    Month format: YYYY-MM.
    """

    try:
        from datetime import datetime

        datetime.strptime(month, "%Y-%m")

        if budget_amount <= 0:
            return {
                "status": "error",
                "message": "Budget amount must be greater than zero"
            }

        async with aiosqlite.connect(DB_PATH) as c:

            await c.execute(
                """
                CREATE TABLE IF NOT EXISTS budgets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    category TEXT NOT NULL,
                    month TEXT NOT NULL,
                    budget_amount REAL NOT NULL,
                    UNIQUE(category, month)
                )
                """
            )

            await c.execute(
                """
                INSERT INTO budgets (
                    category,
                    month,
                    budget_amount
                )
                VALUES (?, ?, ?)

                ON CONFLICT(category, month)
                DO UPDATE SET
                    budget_amount = excluded.budget_amount
                """,
                (category, month, budget_amount)
            )

            await c.commit()

            return {
                "status": "success",
                "message": "Monthly budget saved successfully",
                "category": category,
                "month": month,
                "budget_amount": budget_amount
            }

    except ValueError:
        return {
            "status": "error",
            "message": "Invalid month format. Use YYYY-MM."
        }

    except Exception as e:
        return {
            "status": "error",
            "message": str(e)
        }


# CHECK BUDGET STATUS
@mcp.tool()
async def budget_status(category: str, month: str):
    """
    Check monthly spending against the category budget.
    Month format: YYYY-MM.
    """

    try:
        from datetime import datetime

        datetime.strptime(month, "%Y-%m")

        async with aiosqlite.connect(DB_PATH) as c:

            # Get category budget
            cur = await c.execute(
                """
                SELECT budget_amount
                FROM budgets
                WHERE category = ? AND month = ?
                """,
                (category, month)
            )

            budget = await cur.fetchone()

            if budget is None:
                return {
                    "status": "error",
                    "message": "No budget found for this category and month"
                }

            # Calculate total spending
            cur = await c.execute(
                """
                SELECT COALESCE(SUM(amount), 0)
                FROM expenses
                WHERE category = ?
                AND substr(date, 1, 7) = ?
                """,
                (category, month)
            )

            spent = (await cur.fetchone())[0]

            budget_amount = budget[0]
            remaining = budget_amount - spent

            percentage_used = round(
                (spent / budget_amount) * 100, 2
            )

            if remaining < 0:
                status = "Exceeded"
            elif remaining == 0:
                status = "Fully Used"
            else:
                status = "Within Budget"

            return {
                "category": category,
                "month": month,
                "budget": budget_amount,
                "spent": spent,
                "remaining": round(remaining, 2),
                "percentage_used": percentage_used,
                "status": status
            }

    except ValueError:
        return {
            "status": "error",
            "message": "Invalid month format. Use YYYY-MM."
        }

    except Exception as e:
        return {
            "status": "error",
            "message": str(e)
        }

@mcp.resource("expense:///categories", mime_type="application/json")  # Changed: expense:// → expense:///
def categories():
    try:
        # Provide default categories if file doesn't exist
        default_categories = {
            "categories": [
                "Food & Dining",
                "Transportation",
                "Shopping",
                "Entertainment",
                "Bills & Utilities",
                "Healthcare",
                "Travel",
                "Education",
                "Business",
                "Other"
            ]
        }

        try:
            with open(CATEGORIES_PATH, "r", encoding="utf-8") as f:
                return f.read()
        except FileNotFoundError:
            import json
            return json.dumps(default_categories, indent=2)
    except Exception as e:
        return f'{{"error": "Could not load categories: {str(e)}"}}'


# Start the server
if __name__ == "__main__":
    mcp.run(transport="http", host="0.0.0.0", port=8000)
    # mcp.run()