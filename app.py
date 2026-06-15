import os
import sqlite3
import smtplib
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
from werkzeug.utils import secure_filename
from flask import Flask, render_template, request, redirect, url_for, session, flash, send_from_directory

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / os.environ.get("DATABASE_NAME", "tickets_ti.db")
UPLOAD_FOLDER = BASE_DIR / "uploads"
UPLOAD_FOLDER.mkdir(exist_ok=True)

ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp", "pdf", "doc", "docx", "xls", "xlsx", "txt", "zip", "rar"}

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "cambiar_esta_clave_en_render")
app.config["UPLOAD_FOLDER"] = str(UPLOAD_FOLDER)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024

ADMIN_USER = os.environ.get("ADMIN_USER", "Admin")
ADMIN_PASS = os.environ.get("ADMIN_PASS", "123456")


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tickets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nombres TEXT NOT NULL,
                correo TEXT NOT NULL,
                telefono TEXT,
                usuario TEXT,
                area TEXT,
                prioridad TEXT DEFAULT 'Media',
                asunto TEXT NOT NULL,
                descripcion TEXT NOT NULL,
                archivo TEXT,
                estado TEXT DEFAULT 'Pendiente',
                creado_en TEXT NOT NULL
            )
            """
        )
        conn.commit()


def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def send_ticket_email(ticket):
    smtp_host = os.environ.get("SMTP_HOST")
    smtp_port = int(os.environ.get("SMTP_PORT", "465"))
    smtp_user = os.environ.get("SMTP_USER")
    smtp_pass = os.environ.get("SMTP_PASS")
    mail_from = os.environ.get("MAIL_FROM", smtp_user or "")
    if not all([smtp_host, smtp_user, smtp_pass, mail_from, ticket.get("correo")]):
        return False, "SMTP no configurado"

    msg = EmailMessage()
    msg["Subject"] = f"Ticket TI #{ticket['id']} registrado - {ticket['asunto']}"
    msg["From"] = mail_from
    msg["To"] = ticket["correo"]
    msg.set_content(
        f"Hola {ticket['nombres']},\n\n"
        f"Tu incidencia fue registrada correctamente.\n\n"
        f"Ticket: #{ticket['id']}\n"
        f"Asunto: {ticket['asunto']}\n"
        f"Prioridad: {ticket.get('prioridad', 'Media')}\n"
        f"Estado: {ticket.get('estado', 'Pendiente')}\n\n"
        "El área de TI revisará tu solicitud.\n\n"
        "Mesa de Ayuda TI - Camiones Chinos Perú"
    )
    try:
        if smtp_port == 465:
            with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=20) as smtp:
                smtp.login(smtp_user, smtp_pass)
                smtp.send_message(msg)
        else:
            with smtplib.SMTP(smtp_host, smtp_port, timeout=20) as smtp:
                smtp.starttls()
                smtp.login(smtp_user, smtp_pass)
                smtp.send_message(msg)
        return True, "Correo enviado"
    except Exception as exc:
        return False, str(exc)


@app.before_request
def ensure_db():
    init_db()


@app.route("/")
def inicio():
    return render_template("inicio.html", title="Mesa de Ayuda TI")


@app.route("/ticket", methods=["GET", "POST"])
def usuario():
    if request.method == "POST":
        nombres = request.form.get("nombres", "").strip()
        correo = request.form.get("correo", "").strip()
        telefono = request.form.get("telefono", "").strip()
        usuario = request.form.get("usuario", "").strip()
        area = request.form.get("area", "").strip()
        prioridad = request.form.get("prioridad", "Media").strip()
        asunto = request.form.get("asunto", "").strip()
        descripcion = request.form.get("descripcion", "").strip()

        if not nombres or not correo or not asunto or not descripcion:
            flash("Completa los campos obligatorios.", "error")
            return redirect(url_for("usuario"))
        if telefono and (not telefono.isdigit() or len(telefono) != 9):
            flash("El teléfono debe tener 9 dígitos.", "error")
            return redirect(url_for("usuario"))

        archivo_nombre = None
        archivo = request.files.get("archivo")
        if archivo and archivo.filename:
            if not allowed_file(archivo.filename):
                flash("Tipo de archivo no permitido.", "error")
                return redirect(url_for("usuario"))
            safe_name = secure_filename(archivo.filename)
            archivo_nombre = f"{datetime.now().strftime('%Y%m%d%H%M%S')}_{safe_name}"
            archivo.save(UPLOAD_FOLDER / archivo_nombre)

        creado_en = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with get_conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO tickets (nombres, correo, telefono, usuario, area, prioridad, asunto, descripcion, archivo, creado_en)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (nombres, correo, telefono, usuario, area, prioridad, asunto, descripcion, archivo_nombre, creado_en),
            )
            ticket_id = cur.lastrowid
            conn.commit()

        ticket = {"id": ticket_id, "nombres": nombres, "correo": correo, "prioridad": prioridad, "asunto": asunto, "estado": "Pendiente"}
        send_ticket_email(ticket)
        return redirect(url_for("ticket_creado", ticket_id=ticket_id))

    return render_template("usuario.html", title="Enviar incidencia")


@app.route("/ticket-creado/<int:ticket_id>")
def ticket_creado(ticket_id):
    return render_template("ticket_creado.html", ticket_id=ticket_id, title="Ticket creado")


@app.route("/admin-login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user = request.form.get("usuario", "")
        password = request.form.get("clave", "")
        if user == ADMIN_USER and password == ADMIN_PASS:
            session["admin"] = True
            return redirect(url_for("admin"))
        flash("Usuario o clave incorrectos.", "error")
    return render_template("login.html", title="Acceso administrador")


@app.route("/admin")
def admin():
    if not session.get("admin"):
        return redirect(url_for("login"))
    estado = request.args.get("estado", "")
    query = "SELECT * FROM tickets"
    params = []
    if estado:
        query += " WHERE estado = ?"
        params.append(estado)
    query += " ORDER BY id DESC"
    with get_conn() as conn:
        tickets = conn.execute(query, params).fetchall()
    return render_template("admin.html", tickets=tickets, estado=estado, title="Panel administrador")


@app.route("/admin/ticket/<int:ticket_id>", methods=["GET", "POST"])
def detalle(ticket_id):
    if not session.get("admin"):
        return redirect(url_for("login"))
    with get_conn() as conn:
        if request.method == "POST":
            estado = request.form.get("estado", "Pendiente")
            conn.execute("UPDATE tickets SET estado = ? WHERE id = ?", (estado, ticket_id))
            conn.commit()
            flash("Estado actualizado.", "success")
        ticket = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
    if not ticket:
        flash("Ticket no encontrado.", "error")
        return redirect(url_for("admin"))
    return render_template("detalle.html", ticket=ticket, title=f"Ticket #{ticket_id}")


@app.route("/uploads/<path:filename>")
def uploads(filename):
    if not session.get("admin"):
        return redirect(url_for("login"))
    return send_from_directory(app.config["UPLOAD_FOLDER"], filename)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("inicio"))


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=True)
