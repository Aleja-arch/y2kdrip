"""
Y2K DRIP - E-commerce Flask App
Estilo dosmilero (Y2K) con Python + SQLite + HTML/CSS
Arquitectura POO con clases Usuario, Producto, Carrito, Pedido
"""
import os
import sqlite3
from datetime import datetime
from functools import wraps
from flask import (
    Flask, render_template, request, redirect, url_for,
    session, flash, g, abort
)
from werkzeug.security import generate_password_hash, check_password_hash

# ---------------------------------------------------------------------------
# Configuración
# ---------------------------------------------------------------------------
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_PATH = os.path.join(BASE_DIR, "instance", "y2kdrip.db")

app = Flask(__name__)
app.config["SECRET_KEY"] = "y2k-drip-super-secret-change-me"
app.config["DATABASE"] = DB_PATH


# ---------------------------------------------------------------------------
# Capa de acceso a datos (SQLite)
# ---------------------------------------------------------------------------
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(open(os.path.join(BASE_DIR, "tienda.sql")).read())
    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# MODELOS (POO)
# ---------------------------------------------------------------------------
class Usuario:
    def __init__(self, id, nombre, email, password_hash, rol="cliente"):
        self.id = id
        self.nombre = nombre
        self.email = email
        self._password_hash = password_hash
        self.rol = rol

    def verificar_password(self, password: str) -> bool:
        return check_password_hash(self._password_hash, password)

    @property
    def es_admin(self) -> bool:
        return self.rol == "admin"

    @staticmethod
    def crear(nombre, email, password, rol="cliente"):
        db = get_db()
        pwd = generate_password_hash(password)
        cur = db.execute(
            "INSERT INTO usuarios (nombre, email, password, rol) VALUES (?,?,?,?)",
            (nombre, email, pwd, rol),
        )
        db.commit()
        return cur.lastrowid

    @staticmethod
    def por_email(email):
        row = get_db().execute(
            "SELECT * FROM usuarios WHERE email=?", (email,)
        ).fetchone()
        return Usuario(row["id"], row["nombre"], row["email"],
                       row["password"], row["rol"]) if row else None

    @staticmethod
    def por_id(uid):
        row = get_db().execute(
            "SELECT * FROM usuarios WHERE id=?", (uid,)
        ).fetchone()
        return Usuario(row["id"], row["nombre"], row["email"],
                       row["password"], row["rol"]) if row else None


class Producto:
    def __init__(self, id, nombre, precio, stock, descripcion,
                 imagen, categoria_id, categoria=None, trending=0):
        self.id = id
        self.nombre = nombre
        self.precio = precio
        self.stock = stock
        self.descripcion = descripcion
        self.imagen = imagen
        self.categoria_id = categoria_id
        self.categoria = categoria
        self.trending = trending

    @staticmethod
    def listar(categoria=None, busqueda=None, orden=None):
        sql = """SELECT p.*, c.nombre AS categoria
                 FROM productos p LEFT JOIN categorias c ON p.categoria_id=c.id
                 WHERE 1=1"""
        params = []
        if categoria and categoria != "all":
            sql += " AND c.nombre = ?"
            params.append(categoria)
        if busqueda:
            sql += " AND (p.nombre LIKE ? OR p.descripcion LIKE ?)"
            q = f"%{busqueda}%"
            params += [q, q]
        if orden == "price-asc":
            sql += " ORDER BY p.precio ASC"
        elif orden == "price-desc":
            sql += " ORDER BY p.precio DESC"
        elif orden == "name":
            sql += " ORDER BY p.nombre ASC"
        rows = get_db().execute(sql, params).fetchall()
        return [Producto(**dict(r)) for r in rows]

    @staticmethod
    def por_id(pid):
        row = get_db().execute("""
            SELECT p.*, c.nombre AS categoria
            FROM productos p LEFT JOIN categorias c ON p.categoria_id=c.id
            WHERE p.id=?""", (pid,)).fetchone()
        return Producto(**dict(row)) if row else None

    def tallas(self):
        return [r["nombre"] for r in get_db().execute("""
            SELECT t.nombre FROM tallas t
            JOIN producto_talla pt ON pt.talla_id=t.id
            WHERE pt.producto_id=?""", (self.id,)).fetchall()]


class Carrito:
    """Carrito basado en sesión (persistente para usuarios logueados via DB)."""

    @staticmethod
    def items():
        items = []
        total = 0.0
        for key, qty in session.get("cart", {}).items():
            pid, talla = key.split("|")
            p = Producto.por_id(int(pid))
            if not p:
                continue
            subtotal = p.precio * qty
            total += subtotal
            items.append({"producto": p, "talla": talla,
                          "cantidad": qty, "subtotal": subtotal})
        return items, total

    @staticmethod
    def agregar(pid, talla, qty=1):
        cart = session.get("cart", {})
        key = f"{pid}|{talla}"
        cart[key] = cart.get(key, 0) + qty
        session["cart"] = cart

    @staticmethod
    def actualizar(pid, talla, qty):
        cart = session.get("cart", {})
        key = f"{pid}|{talla}"
        if qty <= 0:
            cart.pop(key, None)
        else:
            cart[key] = qty
        session["cart"] = cart

    @staticmethod
    def vaciar():
        session["cart"] = {}

    @staticmethod
    def total_items():
        return sum(session.get("cart", {}).values())


class Pedido:
    @staticmethod
    def crear(usuario_id, items, total):
        db = get_db()
        cur = db.execute(
            "INSERT INTO pedidos (usuario_id, fecha, total) VALUES (?,?,?)",
            (usuario_id, datetime.utcnow().isoformat(), total),
        )
        pid = cur.lastrowid
        for it in items:
            db.execute("""INSERT INTO detalle_pedido
                (pedido_id, producto_id, cantidad, precio, talla)
                VALUES (?,?,?,?,?)""",
                (pid, it["producto"].id, it["cantidad"],
                 it["producto"].precio, it["talla"]))
        db.commit()
        return pid

    @staticmethod
    def por_usuario(uid):
        return get_db().execute(
            "SELECT * FROM pedidos WHERE usuario_id=? ORDER BY fecha DESC",
            (uid,)).fetchall()

    @staticmethod
    def detalle(pid):
        return get_db().execute("""
            SELECT dp.*, p.nombre, p.imagen FROM detalle_pedido dp
            JOIN productos p ON p.id=dp.producto_id
            WHERE dp.pedido_id=?""", (pid,)).fetchall()


# ---------------------------------------------------------------------------
# Decoradores de auth
# ---------------------------------------------------------------------------
def login_required(f):
    @wraps(f)
    def wrapper(*a, **kw):
        if "user_id" not in session:
            flash("Debes iniciar sesión ✧", "warning")
            return redirect(url_for("login", next=request.path))
        return f(*a, **kw)
    return wrapper


def admin_required(f):
    @wraps(f)
    def wrapper(*a, **kw):
        u = current_user()
        if not u or not u.es_admin:
            abort(403)
        return f(*a, **kw)
    return wrapper


def current_user():
    uid = session.get("user_id")
    return Usuario.por_id(uid) if uid else None


@app.context_processor
def inject_globals():
    return {
        "current_user": current_user(),
        "cart_count": Carrito.total_items(),
        "categorias": [r["nombre"] for r in get_db()
                       .execute("SELECT nombre FROM categorias").fetchall()],
    }


# ---------------------------------------------------------------------------
# RUTAS / CONTROLADORES
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    productos = Producto.listar()
    trending = [p for p in productos if p.trending][:4]
    destacados = productos[:8]
    cats = get_db().execute("SELECT * FROM categorias").fetchall()
    return render_template("index.html", trending=trending,
                           destacados=destacados, cats=cats)


@app.route("/shop")
def shop():
    cat = request.args.get("categoria", "all")
    q = request.args.get("q", "")
    orden = request.args.get("orden", "")
    productos = Producto.listar(categoria=cat, busqueda=q, orden=orden)
    cats = get_db().execute("SELECT * FROM categorias").fetchall()
    return render_template("shop.html", productos=productos,
                           cats=cats, cat_activa=cat, q=q, orden=orden)


@app.route("/producto/<int:pid>")
def producto_detalle(pid):
    p = Producto.por_id(pid)
    if not p:
        abort(404)
    return render_template("product_detail.html",
                           producto=p, tallas=p.tallas())


@app.route("/carrito/agregar/<int:pid>", methods=["POST"])
def carrito_agregar(pid):
    talla = request.form.get("talla", "M")
    Carrito.agregar(pid, talla)
    flash("Producto agregado al carrito ✧", "success")
    return redirect(request.referrer or url_for("shop"))


@app.route("/carrito")
def carrito():
    items, total = Carrito.items()
    return render_template("cart.html", items=items, total=total)


@app.route("/carrito/actualizar", methods=["POST"])
def carrito_actualizar():
    pid = request.form["pid"]
    talla = request.form["talla"]
    qty = int(request.form["qty"])
    Carrito.actualizar(int(pid), talla, qty)
    return redirect(url_for("carrito"))


@app.route("/checkout", methods=["POST"])
@login_required
def checkout():
    items, total = Carrito.items()
    if not items:
        flash("Tu carrito está vacío", "warning")
        return redirect(url_for("carrito"))
    pid = Pedido.crear(session["user_id"], items, total)
    Carrito.vaciar()
    flash(f"¡Pedido #{pid} creado con éxito! ✧", "success")
    return redirect(url_for("perfil"))


# -- Auth ---------------------------------------------------------------
@app.route("/registro", methods=["GET", "POST"])
def registro():
    if request.method == "POST":
        nombre = request.form["nombre"].strip()
        email = request.form["email"].strip().lower()
        password = request.form["password"]
        if not nombre or not email or len(password) < 6:
            flash("Completa todos los campos (password ≥ 6 caracteres)", "error")
        elif Usuario.por_email(email):
            flash("Ese email ya está registrado", "error")
        else:
            uid = Usuario.crear(nombre, email, password)
            session["user_id"] = uid
            flash("¡Bienvenida al drip! ✧", "success")
            return redirect(url_for("index"))
    return render_template("registro.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form["email"].strip().lower()
        password = request.form["password"]
        u = Usuario.por_email(email)
        if u and u.verificar_password(password):
            session["user_id"] = u.id
            flash(f"Hola {u.nombre} ✧", "success")
            return redirect(request.args.get("next") or url_for("index"))
        flash("Credenciales inválidas", "error")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("Sesión cerrada ✧", "info")
    return redirect(url_for("index"))


@app.route("/perfil")
@login_required
def perfil():
    pedidos = Pedido.por_usuario(session["user_id"])
    pedidos_detalle = [(p, Pedido.detalle(p["id"])) for p in pedidos]
    return render_template("perfil.html", pedidos=pedidos_detalle)


# -- Admin --------------------------------------------------------------
@app.route("/admin")
@admin_required
def admin():
    productos = Producto.listar()
    return render_template("admin.html", productos=productos)


@app.route("/admin/producto/nuevo", methods=["POST"])
@admin_required
def admin_producto_nuevo():
    db = get_db()
    db.execute("""INSERT INTO productos
        (nombre, precio, stock, descripcion, imagen, categoria_id, trending)
        VALUES (?,?,?,?,?,?,?)""", (
        request.form["nombre"],
        float(request.form["precio"]),
        int(request.form["stock"]),
        request.form["descripcion"],
        request.form["imagen"] or "placeholder.svg",
        int(request.form["categoria_id"]),
        1 if request.form.get("trending") else 0,
    ))
    db.commit()
    flash("Producto creado ✧", "success")
    return redirect(url_for("admin"))


@app.route("/admin/producto/<int:pid>/eliminar", methods=["POST"])
@admin_required
def admin_producto_eliminar(pid):
    db = get_db()
    db.execute("DELETE FROM productos WHERE id=?", (pid,))
    db.commit()
    flash("Producto eliminado", "info")
    return redirect(url_for("admin"))


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
@app.cli.command("init-db")
def cli_init_db():
    init_db()
    print("DB inicializada ✧")


if __name__ == "__main__":
    if not os.path.exists(DB_PATH):
        init_db()
        # seed
        from seed import seed
        seed()
    app.run(debug=True, host="0.0.0.0", port=5000)
