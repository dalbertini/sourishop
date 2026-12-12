#!/usr/bin/env python3
# SourisHop - client : le PC controle. Il ecoute sur le port et rejoue
# la souris et le clavier envoyes par le serveur.
# Sortie de secours : ramener la souris au bord GAUCHE de cet ecran, ou F12.
import configparser
import ctypes
import json
import os
import socket
import threading

from pynput import mouse, keyboard

BORD = 4


class Client:
    def __init__(self):
        cfg = configparser.ConfigParser()
        cfg.read("config.ini", encoding="utf-8")
        self.port = cfg.getint("common", "port", fallback=51234)

        user32 = ctypes.windll.user32
        self.cw = user32.GetSystemMetrics(0)
        self.ch = user32.GetSystemMetrics(1)

        self.controle = False     # True = le serveur nous pilote
        self.injectant = False    # True quand on rejoue un evenement nous-memes
        self.sock_conn = None
        self.verrou = threading.Lock()
        self.souris = mouse.Controller()
        self.clavier = keyboard.Controller()
        self.listeners = []
        print(f"SourisHop client, ecran {self.cw}x{self.ch}, port {self.port}")
        print("F11 pour quitter. F12 ou bord gauche pour rendre la main.")

        # Touche de sortie permanente : sous Windows, Ctrl+C est souvent avale
        # par les threads des listeners pynput, on propose donc F11.
        def touche_sortie(cle, *reste):
            if cle == keyboard.Key.f11:
                print("F11 : arret du client.")
                os._exit(0)
        self.listener_sortie = keyboard.Listener(on_press=touche_sortie)
        self.listener_sortie.start()

    # ---------- evenements locaux (echap) ----------

    def echapper(self):
        """Le client demande la main : on previent le serveur."""
        with self.verrou:
            if not self.controle:
                return
            self.controle = False
            self.arreter_listeners()
        self.envoyer({"t": "back"})
        print("<- main rendue au serveur")

    def souris_locale(self, x, y, *reste):
        # pynput ajoute un argument final 'injected' (True si l'evenement
        # vient d'un programme) : nos propres rejouements ne declenchent pas l'echap
        injecte = bool(reste) and reste[0]
        if self.controle and not injecte and not self.injectant and x <= BORD:
            self.echapper()

    def touche_locale(self, cle, *reste):
        injecte = bool(reste) and reste[0]
        if self.controle and not injecte and not self.injectant and cle == keyboard.Key.f12:
            self.echapper()
            return False  # F12 n'est pas transmis plus loin

    # ---------- rejouer les evenements du serveur ----------

    def rejouer(self, msg):
        t = msg.get("t")
        if t == "mv":
            x, y = self.souris.position
            nx, ny = max(0, min(self.cw - 1, x + msg["dx"])), max(0, min(self.ch - 1, y + msg["dy"]))
            self.injectant = True
            self.souris.position = (nx, ny)
            self.injectant = False
        elif t == "cl":
            bouton = mouse.Button[msg["b"]]
            self.injectant = True
            self.souris.press(bouton) if msg["p"] else self.souris.release(bouton)
            self.injectant = False
        elif t == "sc":
            self.injectant = True
            self.souris.scroll(msg["dx"], msg["dy"])
            self.injectant = False
        elif t == "k":
            cle = self.decode_cle(msg["k"])
            if cle is None:
                return
            self.injectant = True
            self.clavier.press(cle) if msg["s"] == "p" else self.clavier.release(cle)
            self.injectant = False
        elif t == "go":
            with self.verrou:
                if not self.controle:
                    self.controle = True
                    self.demarrer_listeners()
            print("-> controle recu du serveur")
        elif t == "stop":
            with self.verrou:
                self.controle = False
                self.arreter_listeners()

    @staticmethod
    def decode_cle(txt):
        genre, valeur = txt.split(":", 1)
        if genre == "c":
            return keyboard.KeyCode.from_char(valeur)
        try:
            return keyboard.Key[valeur]
        except KeyError:
            return None

    def demarrer_listeners(self):
        self.listeners = [
            mouse.Listener(on_move=self.souris_locale),
            keyboard.Listener(on_press=self.touche_locale, suppress=False),
        ]
        for l in self.listeners:
            l.start()

    def arreter_listeners(self):
        for l in self.listeners:
            l.stop()
        self.listeners = []

    # ---------- reseau ----------

    def envoyer(self, obj):
        if self.sock_conn is not None:
            try:
                self.sock_conn.sendall((json.dumps(obj) + "\n").encode("utf-8"))
            except OSError:
                pass

    def servir(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("0.0.0.0", self.port))
        srv.listen(1)
        print("En attente du serveur...")
        while True:
            conn, addr = srv.accept()
            print(f"Serveur connecte : {addr[0]}")
            self.sock_conn = conn
            self.envoyer({"t": "hello", "w": self.cw, "h": self.ch})
            tampon = b""
            try:
                while True:
                    data = conn.recv(4096)
                    if not data:
                        break
                    tampon += data
                    while b"\n" in tampon:
                        ligne, tampon = tampon.split(b"\n", 1)
                        self.rejouer(json.loads(ligne.decode("utf-8")))
            except OSError:
                pass
            print("Serveur deconnecte.")
            self.sock_conn = None
            with self.verrou:
                self.controle = False
                self.arreter_listeners()

def main():
    client = Client()
    try:
        client.servir()
    except KeyboardInterrupt:
        with client.verrou:
            client.controle = False
            client.arreter_listeners()
        if client.sock_conn is not None:
            try:
                client.sock_conn.close()
            except OSError:
                pass
        print("\nSourisHop client arrete.")


if __name__ == "__main__":
    main()
