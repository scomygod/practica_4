import argparse
from getpass import getpass

from . import repositorio as r, servicios as s

def main():
    parser=argparse.ArgumentParser(description="Administración y operación local del minimercado")
    sub=parser.add_subparsers(dest="accion",required=True)
    inicial=sub.add_parser("crear-admin")
    inicial.add_argument("nombre")
    copia=sub.add_parser("respaldar")
    copia.add_argument("usuario")
    recuperacion=sub.add_parser("restaurar")
    recuperacion.add_argument("usuario")
    recuperacion.add_argument("id")
    recuperacion.add_argument("--servidor-detenido",action="store_true",required=True)
    sub.add_parser("respaldo-programado")
    args=parser.parse_args()
    r.iniciar()
    try:
        if args.accion=="respaldo-programado":
            from . import respaldos
            print(respaldos.respaldar("programador del sistema"))
            return
        clave=getpass("Contraseña: ")
        if args.accion=="crear-admin":
            s.exigir(len(clave)>=10,"Use al menos 10 caracteres")
            s.exigir(clave==getpass("Repita la contraseña: "),"Las contraseñas no coinciden")
            with r.transaccion() as db:
                s.exigir(not r.uno(db,"SELECT id FROM usuario"),"Ya existe una cuenta inicial")
                id=r.insertar(db,"usuario",nombre=args.nombre,clave=s.hash_clave(clave),rol="admin")
                s.auditar(db,{"id":id},"administrador_inicial",id)
            print("Administrador inicial creado.")
            return
        from . import respaldos
        with r.transaccion() as db:
            u=r.uno(db,"SELECT * FROM usuario WHERE nombre=? AND rol='tecnico' AND activo=1",args.usuario)
            s.exigir(u and s.validar_clave(clave,u["clave"]),"Acceso técnico requerido",403)
        if args.accion=="respaldar":
            print(respaldos.respaldar(u["nombre"]))
        else:
            print(respaldos.restaurar(u["nombre"],args.id))
    except s.ErrorOperacion as exc:
        parser.exit(1,f"{exc.detalle}\n")

if __name__=="__main__":
    main()
