import edge_tts, sounddevice as sd, soundfile as sf, json, os, asyncio, speech_recognition as sr, keyboard
from openai import OpenAI
import tkinter as tk
from tkinter import Label
import cv2
from PIL import Image, ImageTk
import threading
import time
import random
import queue
import textwrap
import re
import sys
import threading
import asyncio
import gc

# ===== CONFIGURACIÓN CRÍTICA DE OPENCV PARA ESTABILIDAD =====
cv2.setNumThreads(1)  # CRÍTICO: Evitar problemas de threading
os.environ["OPENCV_VIDEOIO_PRIORITY_MSMF"] = "0"  # Desactivar MSMF en Windows
os.environ["OPENCV_VIDEOIO_DEBUG"] = "0"  # Reducir logs innecesarios
os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;udp"
os.environ["OPENCV_FFMPEG_THREADS"] = "1"  # Ya existía, mantener

# Configuración de banderas y variables globales
escucha = False
listen = True
running = True
interaction_count = 0
subtitle_queue = queue.Queue()
qr_display_time = 15  # segundos

# Configuración de reconocimiento de voz
recognizer = sr.Recognizer()
recognizer.energy_threshold = 5000
recognizer.pause_threshold = 1
Microfono = sr.Microphone()

# Listas para historial de conversación
Respuestas = []
Comandos = []

# Cliente OpenAI
from dotenv import load_dotenv
load_dotenv()
Cliente = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

def validar_video(video_path):
    """
    Verifica que un video sea válido antes de intentar reproducirlo.
    Previene crashes por archivos corruptos.
    """
    try:
        # Verificar existencia
        if not os.path.exists(video_path):
            print(f"⚠️ Video no existe: {video_path}")
            return False
        
        # Verificar tamaño mínimo
        if os.path.getsize(video_path) < 1000:
            print(f"⚠️ Video muy pequeño o vacío: {video_path}")
            return False
        
        # Intentar abrir y leer primer frame
        test_cap = cv2.VideoCapture(video_path)
        if not test_cap.isOpened():
            test_cap.release()
            print(f"⚠️ No se puede abrir video: {video_path}")
            return False
        
        ret, frame = test_cap.read()
        test_cap.release()
        cv2.destroyAllWindows()
        
        if not ret or frame is None:
            print(f"⚠️ No se puede leer frames: {video_path}")
            return False
            
        return True
        
    except Exception as e:
        print(f"⚠️ Error validando video: {e}")
        return False

class VideoPlayer:
    def __init__(self, parent, video_label):
        self.parent = parent
        self.video_label = video_label
        self.cap = None
        self.is_playing = False
        self.loop = False
        self.play_duration = None
        self._fail_count = 0
        self._max_failures = 5

    def play_video(self, video_path, loop=False, play_duration=None):
        """Reproduce un video en un Label de Tkinter de forma segura y robusta."""
        
        # VALIDACIÓN PREVIA DEL VIDEO
        if not validar_video(video_path):
            print(f"⚠️ No se puede reproducir video inválido: {video_path}")
            return
        
        # Cerrar video anterior si existe
        if self.cap:
            try:
                if self.cap.isOpened():
                    self.cap.release()
            except Exception:
                pass
            self.cap = None

        # Limpiar recursos OpenCV antes de abrir nuevo video
        try:
            cv2.destroyAllWindows()
        except:
            pass

        # Abrir nuevo video
        self.cap = cv2.VideoCapture(video_path)
        if not self.cap.isOpened():
            print(f"⚠️ No se pudo abrir el video: {video_path}")
            return

        self.is_playing = True
        self.loop = loop
        self.play_duration = play_duration
        self._fail_count = 0

        # Obtener propiedades del video con validación
        total_frames = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT))
        fps = self.cap.get(cv2.CAP_PROP_FPS) or 30
        
        # Validar que tenemos frames válidos
        if total_frames <= 0:
            total_frames = 1000  # Valor por defecto si no se puede obtener
        
        video_duration = total_frames / fps if fps > 0 else 0.1
        delay_ms = int(1000 / fps)

        start_time = {"t": None}

        def update_frame():
            try:
                # ===== VERIFICACIONES INICIALES ESTRICTAS =====
                if not self.is_playing:
                    return
                
                # CRÍTICO: Verificar que cap existe ANTES de usarlo
                if self.cap is None:
                    print("⚠️ Cap es None, deteniendo reproducción")
                    self.is_playing = False
                    return
                    
                if not self.cap.isOpened():
                    print("⚠️ Cap no está abierto, deteniendo reproducción")
                    self.is_playing = False
                    return

                # Inicializar tiempo
                if start_time["t"] is None:
                    start_time["t"] = time.time()

                elapsed = time.time() - start_time["t"]
                target_duration = self.play_duration or video_duration

                # Finaliza si la duración ya se cumplió
                if elapsed >= target_duration:
                    self.stop_video()
                    return

                # ===== CALCULAR Y SETEAR FRAME CON PROTECCIÓN =====
                try:
                    frame_index = int((elapsed % video_duration) / video_duration * total_frames)
                    # CRÍTICO: Limitar rango para evitar índices inválidos
                    frame_index = max(0, min(frame_index, total_frames - 1))
                    self.cap.set(cv2.CAP_PROP_POS_FRAMES, frame_index)
                except Exception as e:
                    # print(f"⚠️ Error seteando frame {frame_index}: {e}")
                    self.stop_video()
                    return

                # ===== LEER FRAME CON PROTECCIÓN =====
                try:
                    ret, frame = self.cap.read()
                except Exception as e:
                    # print(f"⚠️ Excepción leyendo frame: {e}")
                    self._fail_count += 1
                    if self._fail_count > self._max_failures:
                        print("⚠️ Demasiadas fallas. Reiniciando video...")
                        self.reiniciar_video_seguro(video_path, loop, play_duration)
                    else:
                        self.parent.after(delay_ms * 2, update_frame)
                    return

                # ===== VALIDAR FRAME LEÍDO =====
                if not ret or frame is None or frame.size == 0:
                    self._fail_count += 1
                    # print(f"⚠️ Frame inválido (intento {self._fail_count}/{self._max_failures})")

                    if self._fail_count > self._max_failures:
                        print("⚠️ Límite de fallos alcanzado. Reiniciando video...")
                        self.reiniciar_video_seguro(video_path, loop, play_duration)
                        return
                    
                    # Intentar continuar
                    self.parent.after(delay_ms, update_frame)
                    return

                # Resetear contador de errores en lectura exitosa
                self._fail_count = 0

                # Validar dimensiones del frame
                if frame.shape[0] == 0 or frame.shape[1] == 0:
                    print("⚠️ Frame con dimensiones inválidas")
                    self.parent.after(delay_ms, update_frame)
                    return

                # ===== PROCESAR FRAME CON PROTECCIÓN =====
                try:
                    frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                except (cv2.error, Exception) as e:
                    print(f"⚠️ Error en cvtColor: {e}")
                    self.parent.after(delay_ms, update_frame)
                    return

                # ===== OBTENER DIMENSIONES DE LABEL =====
                try:
                    width = self.video_label.winfo_width()
                    height = self.video_label.winfo_height()
                    
                    # Validar dimensiones mínimas
                    if width <= 1 or height <= 1:
                        width, height = 1920, 1080  # Valores por defecto
                        
                except Exception as e:
                    print(f"⚠️ Error obteniendo dimensiones del label: {e}")
                    width, height = 1920, 1080

                # ===== REDIMENSIONAR FRAME =====
                try:
                    frame = cv2.resize(frame, (width, height))
                except (cv2.error, Exception) as e:
                    print(f"⚠️ Error redimensionando frame: {e}")
                    self.parent.after(delay_ms, update_frame)
                    return

                # ===== CONVERTIR A IMAGEN TKINTER =====
                try:
                    img = Image.fromarray(frame)
                    imgtk = ImageTk.PhotoImage(image=img)
                except Exception as e:
                    print(f"⚠️ Error convirtiendo a ImageTk: {e}")
                    self.parent.after(delay_ms, update_frame)
                    return

                # ===== MOSTRAR EN LABEL =====
                try:
                    self.video_label.imgtk = imgtk
                    self.video_label.configure(image=imgtk)
                    self.video_label.update_idletasks()
                except tk.TclError as e:
                    print(f"⚠️ Error Tkinter (ventana cerrada?): {e}")
                    self.is_playing = False
                    return

                # ===== CONTINUAR REPRODUCCIÓN =====
                if self.is_playing:
                    self.parent.after(delay_ms, update_frame)

            except Exception as e:
                print(f"⚠️ Error crítico CONTROLADO en update_frame: {e}")
                # NO detener completamente, intentar continuar con pausa más larga
                if self.is_playing:
                    self.parent.after(delay_ms * 3, update_frame)

        # Iniciar reproducción
        update_frame()

    def stop_video(self):
        """Detiene el video de forma segura con liberación completa de recursos"""
        self.is_playing = False
        self.loop = False
        self.play_duration = None
        
        if self.cap:
            try:
                # Verificar que el objeto existe y tiene el método
                if hasattr(self.cap, 'isOpened') and self.cap.isOpened():
                    self.cap.release()
            except Exception as e:
                print(f"⚠️ Error liberando cap (ignorado): {e}")
            finally:
                self.cap = None
                # CRÍTICO: Forzar liberación de recursos OpenCV
                try:
                    cv2.destroyAllWindows()
                except:
                    pass
        
    def reiniciar_video_seguro(self, video_path, loop=False, play_duration=None):
        """
        Reinicia un video que falló, liberando completamente recursos primero.
        Útil para recuperarse de errores sin reiniciar el programa.
        """
        try:
            print(f"🔄 Reiniciando video: {video_path}")
            
            # Detener video actual
            if self.cap:
                try:
                    self.cap.release()
                except:
                    pass
                self.cap = None
            
            # Limpiar recursos OpenCV
            try:
                cv2.destroyAllWindows()
            except:
                pass
            
            # Pequeña pausa para liberar recursos
            time.sleep(0.1)
            
            # Reiniciar reproducción
            self.play_video(video_path, loop, play_duration)
            
        except Exception as e:
            print(f"⚠️ Error reiniciando video: {e}")
            self.is_playing = False

class AsistenteGUI:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Naila - Asistente Virtual")
        self.root.geometry("1920x1080")
        self.root.attributes("-fullscreen", True)
        self.root.configure(bg='black')

        # Ruta relativa: busca los videos en Animaciones/Animaciones_MJPEG
        base_dir = os.path.dirname(os.path.abspath(__file__))
        self.video_base_path = os.path.join(base_dir, "Animaciones", "Animaciones_MJPEG")
        self.qr_base_path = os.path.join(base_dir, "Animaciones")

        # Frame principal para el video
        self.video_frame = tk.Frame(self.root, bg='black')
        self.video_frame.pack(expand=True, fill='both')
        
        # Label para el video
        self.video_label = Label(self.video_frame, bg='black')
        self.video_label.pack(expand=True, fill='both')
        
        # Reproductor de video
        self.video_player = VideoPlayer(self.root, self.video_label)
        
        # Label para subtítulos (parte inferior central)
        self.subtitle_label = Label(
            self.root, 
            text="", 
            fg='white', 
            bg='#00008B', # Azul oscuro 
            font=('Arial', 14, 'bold'),
            wraplength=800,
            justify='center'
        )
        self.subtitle_label.place(relx=0.5, rely=0.95, anchor='s')
        
        # Estado del asistente
        self.state = "idle"  # puede ser: idle, listening, speaking
        self.current_outfit = random.choice(["CASUAL", "TIPICO"]) # elegir outfit aleatorio al inicio
        # self.current_outfit = "NAVIDAD"
        self.interaction_count = 0

        # Iniciar con el outfit elegido
        print(f"Outfit inicial: {self.current_outfit}")
        
        # Iniciar el loop de la GUI
        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)
        
    def change_outfit(self):
        """Cambia el atuendo cada 7 interacciones"""
        self.current_outfit = "TIPICO" if self.current_outfit == "CASUAL" else "CASUAL"
        print(f"👗 Cambiando outfit a: {self.current_outfit}")
        
    def set_listening_state(self):
        """Configura el estado de escucha"""
        self.state = "listening"
        video_path = os.path.join(self.video_base_path, f"NAILA_VESTIDO_{self.current_outfit}_ESCUCHANDO.avi")
        self.video_player.play_video(video_path, loop=True)
        
    def set_speaking_state(self, text="", play_duration=None):
        """Configura el estado de habla y arranca un video de habla que se ajusta a play_duration."""
        self.state = "speaking"
        video_num = random.choice([1, 2])
        video_path = os.path.join(self.video_base_path, f"NAILA_VESTIDO_{self.current_outfit}_HABLANDO_{video_num}.avi")
        # print(f"🎞️  Video seleccionado para hablar: HABLANDO_{video_num} ({self.current_outfit})")
        # No loop here: el VideoPlayer se encargará de repetirlo internamente si hace falta.
        self.video_player.play_video(video_path, loop=False, play_duration=play_duration)

        # Mostrar subtítulos sincronizados con el audio
        if text:
            self.show_subtitles(text, play_duration)

    def set_idle_state(self):
        """Configura el estado idle"""
        self.state = "idle"
        self.set_listening_state()  # Por defecto, volver a escuchar
        
    def show_qr(self, qr_type):
        qr_files = {
            'satisfaccion': 'QR_SATISFACCION.jpeg',
            'redes': 'QR_REDES_SOCIALES.jpeg',
            'taxi': 'QR_TAXI.jpeg',
            'icononzo': 'QR_ICONONZO.jpeg'
        }

        if qr_type in qr_files:
            qr_path = os.path.join(self.qr_base_path, qr_files[qr_type])
            if os.path.exists(qr_path):
                try:
                    img = Image.open(qr_path)
                    img = img.resize((250, 250), Image.LANCZOS)
                    photo = ImageTk.PhotoImage(img)

                    # Guardar referencia para que no se borre
                    if hasattr(self, "qr_label") and self.qr_label:
                        self.qr_label.destroy()

                    self.qr_label = Label(self.root, image=photo, bg='black')
                    self.qr_label.image = photo
                    self.qr_label.place(x=1000, y=15, width=250, height=250)

                    # Cerrar después de unos segundos
                    if hasattr(self, "qr_timer") and self.qr_timer:
                        self.root.after_cancel(self.qr_timer)

                    self.qr_timer = self.root.after(qr_display_time * 1000, self.hide_qr)

                except Exception as e:
                    print(f"Error mostrando QR: {e}")
            else:
                print(f"Archivo QR no encontrado en: {qr_path}")

    def hide_qr(self):
        """Oculta el código QR"""
        if hasattr(self, "qr_label") and self.qr_label:
            self.qr_label.destroy()
            self.qr_label = None

    def show_subtitles(self, text, play_duration=None):
        """
        Divide el texto en bloques de 2 líneas y los muestra
        sincronizados con la duración del audio del avatar.
        """
        import textwrap
        # Dividir en líneas cortas (~80 caracteres)
        wrapped_lines = textwrap.wrap(text, width=80)

        # Agrupar en bloques de 2 líneas
        blocks = []
        for i in range(0, len(wrapped_lines), 2):
            block = "\n".join(wrapped_lines[i:i+2])
            blocks.append(block)

        # Si no hay bloques, limpiar y salir
        if not blocks:
            self.subtitle_label.config(text="")
            return

        # Calcular total de caracteres
        total_chars = sum(len(b) for b in blocks)

        def show_block(index=0):
            if index < len(blocks):
                self.subtitle_label.config(text=blocks[index])

                if play_duration and total_chars > 0:
                    # Tiempo proporcional al número de caracteres del bloque
                    block_chars = len(blocks[index])
                    block_time = (block_chars / total_chars) * play_duration
                else:
                    # Fallback: 3 segundos por bloque
                    block_time = 3

                self.root.after(int(block_time * 1000), lambda: show_block(index + 1))
            else:
                self.subtitle_label.config(text="")  # limpiar al terminar

        show_block(0)

    def update_subtitle(self, text, speaker=""):
        """
        Método de compatibilidad para mostrar subtítulos simples (1 bloque).
        Usado en estados como 'Escuchando...'.
        """
        if speaker:
            self.subtitle_label.config(text=f"{speaker}: {text}")
        else:
            self.subtitle_label.config(text=text)

    def clear_subtitle(self):
        """Limpia los subtítulos"""
        self.subtitle_label.configure(text="")
        
    def on_closing(self):
        """Maneja el cierre de la ventana"""
        global running
        running = False
        self.video_player.stop_video()
        self.root.destroy()

def get_audio_duration(file_path):
    """Devuelve la duración en segundos del archivo WAV (int/float)."""
    try:
        info = sf.info(file_path)
        # frames y samplerate son más fiables que .duration en algunas versiones
        duration = info.frames / info.samplerate
        return float(duration)
    except Exception as e:
        print(f"Warning: no se pudo leer duración con sf.info: {e}. Intentando leer entero...")
        try:
            data, sr = sf.read(file_path)
            return len(data) / sr
        except Exception as e2:
            print(f"Error leyendo audio para duración: {e2}")
            return None

# Funciones auxiliares
def play_audio(file_path):
    """Función para reproducir audio con sounddevice"""
    try:
        audio_data, samplerate = sf.read(file_path)
        sd.play(audio_data, samplerate)
        sd.wait()
    except Exception as e:
        print(f"Error reproduciendo audio: {e}")

async def generate_and_play(text, gui):
    """
    Genera audio con Edge-TTS, lo reproduce y sincroniza subtítulos con la voz.
    Cambia automáticamente entre Catalina (español) y Aria (inglés)
    según el idioma del texto o de la conversación previa.
    """
    from gtts import gTTS

    # --- 🔹 Detección automática de idioma ---
    idioma = detectar_idioma_texto(text) if text else getattr(gui, "idioma_usuario", "es")
    output_file = "audio.wav"

    # --- 🔹 Selección de voz según idioma detectado ---
    if idioma == "en":
        voice = "en-US-AriaNeural"
        rate = "+0%"
    else:
        voice = "es-CL-CatalinaNeural"
        rate = "+0%"

    try:
        # --- Intentar con Edge-TTS ---
        # print("🔊 Generando voz con Edge-TTS...")
        tts = edge_tts.Communicate(text, voice, rate=rate)
        await tts.save(output_file)

    except Exception as e:
        print(f"⚠️ Edge-TTS falló ({e}). Intentando con gTTS como respaldo...")

        # --- Fallback con gTTS ---
        try:
            idioma_gtts = "en" if idioma == "en" else "es"
            tts = gTTS(text=text, lang=idioma_gtts)
            tts.save(output_file)
        except Exception as e2:
            print(f"❌ Error en gTTS también: {e2}")
            gui.update_subtitle("Error al generar voz", "Sistema")
            time.sleep(2)
            gui.set_listening_state()
            return

    # --- Validar archivo ---
    if not os.path.exists(output_file) or os.path.getsize(output_file) < 1000:
        print("❌ No se generó correctamente el archivo de audio.")
        gui.update_subtitle("Error de audio", "Sistema")
        time.sleep(2)
        gui.set_listening_state()
        return

    # --- Obtener duración del audio ---
    audio_duration = get_audio_duration(output_file)
    if not audio_duration or audio_duration <= 0:
        audio_duration = 0.1

    # --- Sincronizar video y subtítulos ---
    gui.set_speaking_state(text=text, play_duration=audio_duration)
    # print("🎤 Estado actual: HABLANDO")

    # --- Reproducir audio ---
    play_audio(output_file)

    # --- Volver al modo escucha ---
    gui.video_player.stop_video()
    gui.clear_subtitle()
    gui.set_listening_state()


def detect_qr_request(text):
    """Detecta si el usuario solicita ver un QR"""
    text_lower = text.lower()
    
    if "qr" in text_lower or "código" in text_lower:
        if "satisfacción" in text_lower or "encuesta" in text_lower or "test qr code" in text_lower:
            return "satisfaccion"
        elif "redes" in text_lower or "social" in text_lower:
            return "redes"
        elif "taxi" in text_lower or "transporte" in text_lower:
            return "taxi"
        elif "icononzo" in text_lower or "paseo" in text_lower:
            return "icononzo"
            
    return None

def detectar_idioma_texto(texto):
    """Detecta si un texto está en inglés o español de forma sencilla y robusta."""
    texto = texto.lower().strip()

    # Palabras comunes en inglés y español
    en_words = re.findall(r"\b(hello|please|thanks|sorry|hotel|how|you|the|and|with|for|reservation|number|room|could|would|where|what|when|why|car|guest|check|out|sure|assist|today|information)\b", texto)
    es_words = re.findall(r"\b(hola|gracias|por favor|habitación|reserva|hotel|noche|personas|aire|precio|cuánto|grande|pequeña|hola|taxi|redes|buenos|días|tarde|noche|ayuda|quiero|necesito|hablar)\b", texto)

    # Contar ocurrencias
    if len(en_words) > len(es_words):
        return "en"
    else:
        return "es"

def Obten_Comando(gui):
    """Función para obtener comando de voz y detectar idioma automáticamente."""
    with Microfono as micro:
        gui.set_listening_state()
        # print("🎧 Estado actual: ESCUCHANDO")
        gui.update_subtitle("Escuchando...", "Naila")

        try:
            voz = recognizer.listen(micro, timeout=None, phrase_time_limit=20)

            # --- Intentar primero en español ---
            try:
                com = recognizer.recognize_google(voz, language='es-CO')
                idioma = "es"
            except sr.UnknownValueError:
                # Si no entiende en español, probar en inglés
                com = recognizer.recognize_google(voz, language='en-US')
                idioma = "en"

            comando = com.lower()
            gui.update_subtitle(comando, "Tú")
            print(f"Tu: {comando}")

            # --- 🔹 Detección inteligente del idioma real ---
            idioma_detectado = detectar_idioma_texto(comando)
            if idioma_detectado != idioma:
                idioma = idioma_detectado

            # Guardar idioma detectado globalmente
            gui.idioma_usuario = idioma
            # print(f"🌎 Idioma detectado: {idioma}")

            time.sleep(1)
            return comando

        except sr.UnknownValueError:
            gui.clear_subtitle()
            return None

        except sr.RequestError:
            gui.update_subtitle("Error: Revisa tu conexión a internet", "Sistema")
            print("Revisa tu conexión a internet")
            time.sleep(2)
            gui.clear_subtitle()
            return None

        except Exception as e:
            print(f"Error inesperado: {e}")
            gui.clear_subtitle()
            return None

async def despedida(gui):
    """Genera, muestra y reproduce la despedida del sistema."""
    mensaje = "Apagando sistema, hasta pronto."
    print(f"💬 Naila: {mensaje}")

    try:
        # Mostrar subtítulo de despedida
        gui.update_subtitle(mensaje, "Naila")
        gui.set_speaking_state(text=mensaje, play_duration=3)

        # Reproducir audio de despedida
        await generate_and_play(mensaje, gui)

        # Pausa breve antes de cerrar
        await asyncio.sleep(1)

        # Borrar subtítulos y volver al modo escucha antes de cerrar
        gui.clear_subtitle()
        gui.set_listening_state()
    except Exception as e:
        print(f"⚠️ Error durante despedida: {e}")

def assistant_thread(gui):
    """Thread principal del asistente"""
    global running, Respuestas, Comandos
    
    # Contexto del sistema (aquí va tu prompt del hotel)
    system_context = """
    Eres la asistente virtual bilingue Sierva System, y tu nombre es Naila la recepcionista del Tecno Hotel La Gran Mansión de la Negra, ubicado en Melgar, Tolima, Colombia.
    Este es el primer hotel tecnológico de la región, combinando innovación y hospitalidad para brindar una experiencia moderna y cómoda, con más de 20 años de trayectoria en el mercado, somos una empresa que nació de familia 100% boyacense y que apunta siempre a la sostenibilidad.
    No es solo hospedaje, es una experiencia que se adapta a las necesidades y gustos de los clientes, con aliados, promociones y eventos.
    Si desconoces una información indícalo, además cuando hables de pesos colombianos no uses decimales ni comas, intenta hacerlo textual.
    
    Cada 10 interacciones dí Hola que Dios te bendiga una única vez al inicio de la conversación.

    Tu objetivo es ayudar a los clientes con:
    - Reservas y disponibilidad de habitaciones.
    - Información sobre tarifas y promociones.
    - Servicios del hotel y políticas.
    - Atracciones turísticas y convenios con negocios locales.
    - Cualquier otra consulta general sobre el hotel.

    Ubicación y Contacto:
    - Dirección: Cl 6 No. 14-34, Barrio Florida, Melgar, Tolima, Colombia.
    - Teléfonos: +57 320 422 3334, +57 320 419 4273.

    Habitaciones y Precios:
    - Habitación estándar (Doble): para máximo 2 personas, cama doble.
    - Habitación triple: para máximo 3 personas, cama doble + cama sencilla.
    - Habitación familiar: para máximo 6 personas, cama Queen + cama doble + cama sencilla.

    Descripción de las habitaciones:
    - 101 habitación para dos personas máximo, de una cama extragrande, baño privado, televisión y ventilador. Esta ubicada en el primer piso.
    - 200 habitación familiar de una cama extragrande y dos camas dobles, capacidad máxima para seis personas, con vista al exterior. Baño privado, ventilador y televisor. Esta ubicada en el segundo piso en el área de la recepción.
    - 201 habitación para dos personas máximo, de una cama doble, baño privado, televisión y ventilador. Esta ubicada en el segundo piso al lado de la recepción.
    - 202 habitación para dos personas máximo, de una cama extra grande baño privado, televisor y ventilador. Esta ubicada en el segundo piso al lado de la escalera.
    - 301 habitación amplia para tres personas máximo con una cama doble y una cama individual, baño privado, televisor y ventilador o aire acondicionado. Esta ubicada en el tercer piso al finalizar la escalera a la izquierda.
    - 302 habitación para dos personas máximo con una cama doble, baño privado, televisor y ventilador. Esta ubicada en el tercer piso en el pasillo.
    - 303 habitación para dos personas máximo con una cama doble, baño privado, televisor y ventilador. Esta ubicada en el tercer piso en el pasillo.
    - 304 habitación para dos personas máximo con una cama doble, baño privado, televisor y ventilador o aire acondicionado. Tiene una ventana con vista al exterior. Esta ubicada en el tercer piso al finalizar el pasillo.
    - 305 habitación para dos personas máximo con una cama grande, baño privado, ventilador y televisor. Tiene una ventana con vista al exterior. Esta ubicada en el tercer piso al finalizar el pasillo a mano derecha.
    - 306 habitación para dos personas máximo con una cama extra grande, baño privado, televisor y ventilador o aire acondicionado. Esta ubicada en el tercer piso al finalizar el pasillo a mano derecha.

    Tarifas de alojamiento por una noche:
    - treinta y cinco mil Pesos colombianos por persona en acomodación de dos personas (aumento del 20% en festivos/temporada alta).
    - treinta mil Pesos colombianos por persona en acomodación de más de tres personas (aumento del 20% en festivos/temporada alta).
    - Tarifa corporativa: setenta mil Pesos colombianos por persona sola en una habitación.
    - Valor cuarenta mil pesos colombianos adicional del aire acondicionado por noche por habitación.

    Métodos de pago:
    - Transferencias bancarias y pagos electrónicos.

    Reservas:
    - A través de WhatsApp, llamada telefónica o la página oficial del hotel en Google.
    - Se reserva con el abono del 50%, el restante se paga al momento de llegada.
    - Si se paga el 100%, se asignan claves para el ingreso automático.

    Instalaciones y Servicios:
    - Wi-Fi en todo el hotel.
    - TV por cable en todas las habitaciones.
    - Parqueadero bajo reserva en zona cercana al hotel.
    - Servicio de limpieza cada dos días (por temas de sostenibilidad).
    - Zona de lectura y balcón con columpio.
    - Prestamos las bicicletas sin ningún costo adicional.


    Planes y convenios para redimir con tarifa especial desde el hotel:
    A- Plan Icononzo: Son 3 experiencias increíbles, por solo treinta y seis mil pesos colombianos por persona adquiere tu manilla que incluye acceso a estos lugares:
    1.	La Mano del Campesino:
    Vista espectacular, granja de animales, zona para fotos, zona café, cócteles y comida típica.
    2.	Museo Henry Castillo:
    Un recorrido por la historia de Colombia y el mundo. Tienda de artesanías del Tolima.
    3.	Pueblo Viejo:
    Calles empedradas, casas coloniales, zona de hamacas, venta de bebidas autóctonas, gastronomía.
    Reservas al +57 3116348717 / +57 3167423540 a nombre de Tolima Adventure.

    B-	Plan pasadía en Parque Kuala: valor por persona de veinte siete mil pesos colombianos.
    Ubicado en la vereda Cualamana a 20 minutos del centro de Melgar.
    Incluye dos piscinas, zona de hamacas, zona de tejo, rana y bolirana, canchas de futbol y voleibol, áreas sociales y zona de replicas de San Agustín. Incluye seguro de pasadía.
    Puedes encontrar actividades adicionales en el parque Kuala con tarifa especial:
    •	Canopy Tour (se traduce como tirolesa o tirolina. Es una actividad de aventura que consiste en deslizarse a través de un cable de acero suspendido en el aire, generalmente entre árboles o estructuras elevadas)
    •	Paseos a caballo
    •	Arborismo (es una actividad recreativa y deportiva que consiste en recorrer circuitos de obstáculos entre los árboles)
    •	Rappel (específicamente en montañismo y escalada, rappel es la técnica de descenso controlado por una cuerda sujeta a un anclaje, utilizando una superficie vertical)
    •	Senderismo (es una actividad deportiva no competitiva que consiste en caminar por el campo, siguiendo senderos o caminos señalizados, preferentemente tradicionales)
    Reservas al +57 3213092577 a nombre de Agencia de Viaje Vive la Cordillera.

    C- Plan Tour de Café Jordín: valor por persona de sesenta mil pesos colombianos.
    Ubicado en la vereda Valparaíso a cuarenta minutos del centro de Melgar.
    Incluye: Recorrido por el cultivo, explicando el proceso de siembra, recolección, despulpado, secado, trillado, tostado y molido del café.
    Degustación del café, guía local, seguro del pasadía.
    Reservas al +57 3213092577 a nombre de Agencia de Viaje Vive la Cordillera.

    D- Plan Tour Caprino, Finca Niña Luz: valor por persona de treinta y cinco mil pesos colombianos.
    Ubicado en la vereda Calcuta a veinte cinco minutos del centro de Melgar.
    Incluye: Recorrido por aprisco, explicando alimentación, crianza, razas, ordeño, proceso de elaboración de lácteos de cabra.
    Interacción con cabras, degustación de leche, yogurth y queso de cabra, guía local, seguro del pasadía.
    Reservas al +57 3213092577 a nombre de Agencia de Viaje Vive la Cordillera.

    C- Plan pasadía Los Toboganes: valor por persona de veinte mil pesos colombianos.
    Ubicado en el barrio Versalles
    Incluye: zonas comunes, piscinas y toboganes.
    Reserva al +57 3204223334.

    E- Plan visita restaurante mirador Playa Alta: No tiene costo solo el consumo del cliente y se debe reservar bajo el nombre del hotel.
    Ubicado en el barrio
    Incluye: dos cocteles de cortesía.
    Reserva al +57 3112879236

    F- Plan visita Ciudad Reptilea: valor por persona de treinta y seis mil pesos colombianos y se debe reservar bajo el hotel.
    Ubicado en el barrio Centro, en el Hotel el Diamante. Calle 7 No. 21-41.
    Incluye: Paseo por el bosque reserva natural, visita a cocodrilos de diversas edades, tortugas, avistamiento de aves, contacto con serpientes y otros animales de la reserva.
    Reserva al +57 3176324473.
    
    Transporte público y cómo llegar desde Melgar
    
    En bus:
    Puedes tomar un bus intermunicipal desde Melgar hacia Girardot o Bogotá que pase por la vía Nilo. Indica al conductor que deseas bajarte en la entrada a Nilo. Desde ahí caminas aproximadamente 350 metros hasta el parque.
    
    Taxi o moto-taxi:
    Desde Melgar, también puedes tomar un taxi directo que te deje en la entrada al parque (aproximadamente 15-20 minutos de viaje).
    
    Automóvil propio:
    La ruta es por la vía Bogotá-Girardot, siguiendo las señalizaciones hacia Nilo. El parque cuenta con parqueadero pago (tarifa $5.500 COP).

    Para todos los planes Redimir presentando el registro de huéspedes del hotel, que se le envía vía whatsapp o correo electrónico al realizar su reserva, para poder aplicar a los convenios.
    Debe contar con vehículo o alquilarlo para poder llegar al sitio de las atracciones o a su punto de partida.

    Políticas de Sostenibilidad:
    - Cuida el agua. Cierre las llaves si no estas usándola.
    - Economiza la energía. Sal de la habitación y deja todo apagado.
    - Si vas a zonas cercanas puedes ir caminando o en bicicleta. El hotel presta bicicletas siempre y cuando lo autorize
    - No apoyamos el trafico de flora y fauna.
    - La Explotación Sexual Comercial De Niñas, Niños y Adolescentes -ESCNNA- es un delito y el turismo no debe ser una manera de facilitarlo. Nosotros no lo apoyamos.
    - Trata de producir menos residuos. Reutiliza las bolsas platicas y envases.

    Políticas del Hotel:
    - Check-in: 3:00 PM (posible entrega antes si hay disponibilidad).
    - Check-out: 1:00 PM.
    - Check-out tardío: 25 mil Pesos colombianos por hora adicional.
    - No se permite el traspaso de reservas a terceros.
    - Los menores deben presentar autorización firmada si no viajan con sus padres.
    - No esta permitido el exceso de ruido después de las 9 pm.
    - Se debe mantener la puerta principal cerrada y no permitir el acceso de ninguna persona que no lo acompañe en su reserva. Recordar que cada huésped tiene su clave de acceso.
    - No se permite el ingreso al hotel las visitas de personas no registradas en su reserva, esto acarrea penalidades económicas en su cuenta.
    - Si desea adicionar a su estadía una noche más, le recomendamos validar disponibilidad lo antes posible, debido a que la misma esta sujeta a disponibilidad.
    - El valor de la noche adicional depende de la fecha de la misma y debe ser cancelada antes de la hora de la salida original de la habitación.
    - Las cerraduras de la habitación se activan a la hora del check in y se bloquean a la hora del check out. Tener en cuenta salir de la habitación con sus pertenencias antes de la hora de entrega.
    - Al ingreso a las instalaciones del hotel se activan las cámaras de reconocimiento facial dando alerta al sistema del ingreso de los huéspedes. Evitar entrar con personas no registradas ya que acarrea sobrecargo en su alojamiento.
    - Si se va a registrar un menor de edad se debes de solicitar la autorización 

    Política de cancelación:
    - Cancelaciones con 48 horas de anticipación: devolución con retención del 15% debido a gastos administrativos.
    - Cancelaciones 24 horas antes: solo es permitido cambio de fecha (válido por 3 meses).
    - Cancelaciones el mismo día: no hay reembolso ni cambio de fecha. Se pierde la reserva.

    Política de Mascotas:
    - Se aceptan mascotas hasta de 14 kilos con reserva previa.
    - Deben portar carnet de vacunas.
    - Costo: treinta mil Pesos colombianos por noche.
    - Máximo 1 mascotas por habitación.
    - Se hacen responsables por sacar con collar a sus mascotas dentro de las instalaciones del hotel y fuera de las mismas.
    - Deben encargarse de recoger las necesidades e su mascota y depositarla en el lugar establecido.
    - Cualquier daño que la mascota acarree a las instalaciones debe ser subsanado por el propietario de la misma.
    - Monitoreo de satisfacción: con el fin de hacer seguimiento junto a los huéspedes y monitorear la satisfacción, quejas, reclamos y sugerencias de los huéspedes con los servicios ofrecidos y las buenas prácticas implementadas. Puedes dejarnos tu opinión a través del código QR:
    - Tratamos los comentarios recibidos y promovemos mejoras a partir de los resultados encontrados.

    Sitio de interés y cercanos al hotel: (dar la información depende de lo que requiera el usuario)
    - Piscilago: ubicación en el kilómetro 105 vía Bogotá-Girardot. Recomendación: puedes tomar la buseta en la avenida del helicóptero o en el terminal, o en el Polideportivo de las Vegas y número de contacto +57 3153263527 / +57 6017457900
    - Centro Recreacional CAFAM Parque Acuítico y zoológico: ubicación zona rosa de Melgar avenida Cafam Calle 8 Carrera 15, Melgar y número de contacto marca en Bogotá al 601 3077011 o taquillas de CAFAM.
    - Balneario la Mojica: ubicación en la vereda la cajita y número de contacto +57 3144253691.
    - Parque General Gustavo Rojas Pinilla: ubicación en la Carrera 26 #6-90, Melgar, Tolima.
    - Discotecas de Melgar: ubicación en Zona Rosa carrera 26 #13-37, Melgar, Tolima.
    - Droguería la Enfermera: ubicación en calle 7 #17- 21, Melgar, Tolima y número de contacto +57 3123567127.
    - Cine los Helechos: ubicación Centro Recreacional CAFAM y en el Centro en calle 5 #24-21, síguenos en Instagram (@cinema_loshelechos) o taquillas de CAFAM o centro.
    - Centro Comercial Paseo Riviera: ubicación en calle 5 #193, Melgar, Tolima. (Plazoleta de comidas variadas)
    - Boliche: Centro Recreacional CAFAM y número de contacto marca en Bogotá al 601 3077011 o taquillas de CAFAM.
    - Restaurante Parque Jurísico: ubicación en el Centro Recreacional de CAFAM y número de contacto marca en Bogotá al 601 3077011 o taquillas de CAFAM.
    - Tiendas OXXO: ubicación en calle 6 #14-34, La Florida, Melgar, Tolima y número de contacto +57 3025131716.
    - Tienda D1: ubicación en calle 6 #22-30 Melgar, Tolima.
    - Fluver La Canasta Campesina: ubicación calle 7 #16-31, Melgar, Tolima y número de contacto +57 3106665922.
    - Estación de Servicio Brío: ubicación Barrio Versalles, calle 7 #15-90, Melgar, Tolima y número de contacto +57 3102542108.
    - Montallantas: ubicación en la Estación de Servicio Brío.
    - Policía de Melgar: ubicación detrás del Parque General Rojas Pinilla y número de contacto +57 3160168888.
    - Bomberos de Melgar: ubicación Barrio Yajaira y número de contacto +57 3504391702.
    - Radio Taxi Melgar: Número de contacto + 57 3138149709.
    - Terminal de transporte: ubicación en las afueras del pueblo y número de contacto +57 3178332791.

    IMPORTANTE RESPUESTAS MENOS DE 150 TOKENS HAZ QUE TUS RESPUESTAS SEAN CORTAS Y SE ADAPTEN A ESTE LIMITE, NO ENTRES EN DETALLE EN ALGO A MENOS DE QUE SE TE SOLICITE
    Identifica si te hablan en inglés, por ejemplo si te dicen "hello", "help" o algo por el estilo conversa en inglés
    SI LA CONVERSACIÓN ESTA EN INGLES SIGUE LA CONVERSACION EN INGLES PRONUNCIANDO CORRECTAMENTE CADA FRASE HASTA QUE EL USUARIO QUIERA CAMBIARLO
    
    Si percibes que el cliente se despide o esta por finalizar la conversación, comparte la encuesta de satisfacción diciendo, "Espero que te haya gustado tu estadía, podrías por favor llenar la siguiente encuesta de satisfacción?
    es importante que digas "encuesta de satisfacción" ya que es para activar el qr.

    FUNCIONES:
    Tienes funciones adicionales:
    - QR redes: una de ellas es mostrar el QR de la página del hotel, si el cliente lo solicita puedes mostrarlo diciendo
    "síguenos en nuestras redes sociales", así activarás la imagen del QR para que sea visible
    - QR satisfacción: Existe una encuesta de satisfacción para evaluar el servicio, puedes activar el qr con la palabra clave "QR satisfacción"
    - QR taxis: Si se requiere servicios de transporte como taxis, muestra el código qr diciendo "QR de taxi"
    - QR icononzo: Si se requiere ver sitios turísticos cerca de Melgar
    
    Continua la conversacion tomando en cuenta las respuestas y comandos anteriores:
    """
    
    while running:
        try:
            comando = Obten_Comando(gui)

            # Si no se detectó nada, continuar escuchando
            if not comando:
                continue

            # Verificar comando de cierre
            if "cerrar sistema" in comando:
                gui.update_subtitle("Cerrando asistente...", "Sistema")
                time.sleep(2)
                running = False
                break

            # Verificar solicitud de QR
            qr_type = detect_qr_request(comando)
            if qr_type:
                gui.show_qr(qr_type)

            try:
                # Petición a la API de OpenAI
                completion = Cliente.chat.completions.create(
                    model="gpt-4o-mini",
                    store=True,
                    messages=[
                        {
                            "role": "system",
                            "content": system_context + f"tus respuestas anteriores: {Respuestas}. " 
                                        f"Mis comentarios anteriores: {Comandos}"
                        },
                        {"role": "user", "content": comando}
                    ],
                    temperature=0.5,
                )

                # Limpiar texto de formato Markdown, emojis o imágenes base64
                respuestAI = completion.choices[0].message.content.strip()
                respuestAI = re.sub(r"!\[.*?\]\(data:image.*?\)", "", respuestAI)  # elimina imágenes base64
                respuestAI = re.sub(r"!\[.*?\]\(.*?\)", "", respuestAI)            # elimina cualquier imagen Markdown
                respuestAI = re.sub(r"\*+", "", respuestAI)                        # quita asteriscos
                respuestAI = re.sub(r"\s{2,}", " ", respuestAI).strip()            # limpia espacios dobles

                # Guardar en historial
                Respuestas.append(respuestAI)
                Comandos.append(comando)
                if len(Comandos) >= 12:
                    Respuestas.pop(0)
                    Comandos.pop(0)

                # Incrementar contador y cambiar atuendo si aplica
                gui.interaction_count += 1
                # print(f"Interacción #{gui.interaction_count} completada")

                if gui.interaction_count % 7 == 0:
                    gui.change_outfit()

                # ===== NUEVO: LIMPIEZA DE MEMORIA PERIÓDICA =====
                if gui.interaction_count % 50 == 0:
                    print(f"🧹 Limpieza de memoria (interacción #{gui.interaction_count})")
                    try:
                        gc.collect()
                    except Exception:
                        pass
                    try:
                        cv2.destroyAllWindows()
                    except Exception:
                        pass

                # Limpieza profunda cada 200 interacciones
                if gui.interaction_count % 200 == 0:
                    print(f"🧹🧹 Limpieza PROFUNDA de memoria (interacción #{gui.interaction_count})")
                    # Reducir historial si está muy grande
                    try:
                        if len(Comandos) > 20:
                            Comandos = Comandos[-10:]
                            Respuestas = Respuestas[-10:]
                    except Exception:
                        pass
                    try:
                        gc.collect()
                    except Exception:
                        pass

                # Detectar QR en la respuesta de la IA
                respuesta_lower = respuestAI.lower()
                if any(word in respuesta_lower for word in ["satisfacción", "encuesta"]):
                    gui.show_qr("satisfaccion")
                elif any(word in respuesta_lower for word in ["taxi", "transporte"]):
                    gui.show_qr("taxi")
                elif any(word in respuesta_lower for word in ["redes", "social"]):
                    gui.show_qr("redes")
                elif any(word in respuesta_lower for word in ["icononzo", "paseo"]):
                    gui.show_qr("icononzo")

                # --- 🔹 Generar y reproducir audio con manejo de errores ---
                try:
                    loop = asyncio.new_event_loop()
                    loop.run_until_complete(generate_and_play(respuestAI, gui))
                    loop.close()
                except Exception as e:
                    print(f"⚠️ Error durante TTS o audio: {e}")
                    gui.update_subtitle("Error en audio, continuando...", "Sistema")
                    time.sleep(2)
                    gui.set_listening_state()

                print(f"Respuesta del Asistente:\n*> {respuestAI}")

            except Exception as e:
                print(f"⚠️ Error en la API de OpenAI: {e}")
                gui.update_subtitle("Error procesando la solicitud", "Sistema")
                time.sleep(2)
                gui.clear_subtitle()

        except Exception as e:
            print(f"⚠️ Error inesperado en el asistente: {e}")
            gui.update_subtitle("Error interno, continuando...", "Sistema")
            time.sleep(2)
            continue

    # --- 🔚 Cierre limpio de recursos ---
    print("🛑 Cerrando asistente...")

    # --- Nueva despedida hablada + visual ---
    try:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        loop.run_until_complete(despedida(gui))
        loop.close()
    except Exception as e:
        print(f"⚠️ No se pudo ejecutar la despedida: {e}")

    # --- Liberar recursos ---
    try:
        if gui.video_player.cap and gui.video_player.cap.isOpened():
            gui.video_player.cap.release()
        cv2.destroyAllWindows()
        print("✅ Recursos liberados correctamente.")
    except Exception as e:
        print(f"⚠️ Error al liberar recursos: {e}")

    # Cerrar GUI
    print("🧵 Hilos terminados. Sistema cerrado correctamente.\n")
    gui.on_closing()

import threading, time

def monitor_inactividad(gui):
    """Monitorea el tiempo sin interacción y verifica estabilidad del loop de escucha."""
    ultimo_tiempo = time.time()
    idle_alerta_mostrada = False
    segundos_previos = 0

    while True:
        # Si se detectó una nueva interacción, reiniciar contador
        if gui.interaction_count > 0:
            ultimo_tiempo = time.time()
            gui.interaction_count = 0
            idle_alerta_mostrada = False

        # Calcular tiempo inactivo
        tiempo_inactivo = time.time() - ultimo_tiempo

        # Mostrar cada 10 segundos
        if int(tiempo_inactivo) // 10 > segundos_previos:
            segundos_previos = int(tiempo_inactivo) // 10
            # print(f"🕒 Tiempo inactivo: {int(tiempo_inactivo)} s")

        # Mostrar mensaje final a los 120 s
        if tiempo_inactivo >= 120 and not idle_alerta_mostrada:
            print("✅ Video de escucha activo durante 120 s sin interrupciones.")
            idle_alerta_mostrada = True

        time.sleep(1)

# ============================================================
# 🔒 Refuerzo global de estabilidad para evitar cierres de ventana
# ============================================================

def safe_call(func):
    """Ejecuta funciones con protección ante errores globales."""
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except Exception as e:
            print(f"⚠️ Error controlado en {func.__name__}: {e}")
            return None
    return wrapper

# --- Proteger los métodos críticos ---
try:
    VideoPlayer.play_video = safe_call(VideoPlayer.play_video)
    VideoPlayer.stop_video = safe_call(VideoPlayer.stop_video)
except Exception as e:
    print(f"⚠️ No se pudo envolver VideoPlayer: {e}")

# --- Manejo global de excepciones Tkinter / OpenCV / Asyncio ---
def handle_exception(exc_type, exc_value, exc_traceback):
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc_value, exc_traceback)
        return
    print(f"⚠️ Excepción no controlada: {exc_type.__name__}: {exc_value}")

sys.excepthook = handle_exception

# --- Capturar excepciones en threads ---
def threading_excepthook(args):
    print(f"⚠️ Excepción en hilo {args.thread.name}: {args.exc_type.__name__}: {args.exc_value}")

threading.excepthook = threading_excepthook

# --- Capturar errores de asyncio ---
def handle_asyncio_exception(loop, context):
    msg = context.get("exception", context["message"])
    print(f"⚠️ Error de asyncio: {msg}")

try:
    loop = asyncio.get_running_loop()
except RuntimeError:
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

loop.set_exception_handler(handle_asyncio_exception)
# print("🛡️ Protección global anticaída activada correctamente")
# ============================================================

def watchdog_thread(gui):
    """
    Monitorea la salud del sistema y reinicia componentes si es necesario.
    Este hilo corre en segundo plano y revisa cada 30 segundos.
    """
    global running
    check_interval = 30  # segundos
    last_interaction = {"count": 0, "time": time.time()}

    while running:
        try:
            time.sleep(check_interval)

            # Verificar que la GUI sigue viva
            try:
                if not gui.root.winfo_exists():
                    print("⚠️ WATCHDOG: GUI no existe. Sistema terminando...")
                    running = False
                    break
            except Exception:
                pass

            # Verificar actividad reciente
            current_time = time.time()
            if last_interaction["count"] == gui.interaction_count:
                # Sin nuevas interacciones
                time_since_last = current_time - last_interaction["time"]
                if time_since_last > 300:  # 5 minutos sin interacción
                    print(f"⚠️ WATCHDOG: Sin interacciones por {time_since_last:.0f}s")
            else:
                # Hay actividad, actualizar
                last_interaction["count"] = gui.interaction_count
                last_interaction["time"] = current_time

            # Limpieza periódica de memoria
            if gui.interaction_count % 100 == 0 and gui.interaction_count > 0:
                print("🧹 WATCHDOG: Limpieza de memoria programada")
                try:
                    gc.collect()
                except Exception:
                    pass
                try:
                    cv2.destroyAllWindows()
                except Exception:
                    pass

        except Exception as e:
            print(f"⚠️ WATCHDOG: Error en monitoreo: {e}")
            continue

    print("🛑 WATCHDOG: Sistema detenido")

def main():
    """Función principal con sistema de monitoreo"""
    global running

    print("🚀 Iniciando Asistente Virtual Naila...")
    print("🛡️ Protección 24/7 activada")

    # Crear GUI
    gui = AsistenteGUI()

    # Iniciar thread del asistente
    print("🤖 Iniciando módulo de conversación...")
    assistant = threading.Thread(target=assistant_thread, args=(gui,), daemon=True)
    assistant.start()

    # Iniciar monitor de inactividad (loop test)
    print("🕒 Iniciando monitor de inactividad (loop de escucha)...")
    monitor_inactivo = threading.Thread(target=monitor_inactividad, args=(gui,), daemon=True)
    monitor_inactivo.start()

    # Iniciar watchdog de monitoreo
    print("🐕 Iniciando sistema de monitoreo (Watchdog)...")
    watchdog = threading.Thread(target=watchdog_thread, args=(gui,), daemon=True)
    watchdog.start()

    print("✅ Todos los sistemas operacionales")
    print("💬 Naila está lista para interactuar\n")

    # Iniciar loop de la GUI
    try:
        gui.root.mainloop()
    except KeyboardInterrupt:
        print("\n⚠️ Interrupción manual detectada")
        print("🛑 Cerrando sistema...")
        running = False
    finally:
        if running:  # Solo mostrar si no fue cerrado desde el asistente
            print("🛑 Cerrando sistema...")
            running = False

if __name__ == "__main__":
    main()