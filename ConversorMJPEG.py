import os
import subprocess

# 📂 Carpeta donde tienes los videos originales
input_dir = r"C:\Users\USER\Desktop\Tecnoparque SENA PyR\Diseño de avatar para el sistema de captación de voz con inteligencia artificial\NailaV2\Animaciones"

# 📂 Carpeta donde se guardarán los convertidos
output_dir = os.path.join(input_dir, "Animaciones_MJPEG")
os.makedirs(output_dir, exist_ok=True)

# Ruta completa de ffmpeg.exe
FFMPEG_PATH = r"C:\ffmpeg\ffmpeg-8.0-full_build\bin\ffmpeg.exe"

# Extensiones de video que vamos a buscar
video_exts = (".mp4", ".mov", ".mkv", ".avi", ".wmv")

def convert_to_mjpeg(input_path, output_path):
    """Convierte un video a formato AVI MJPEG con audio PCM"""
    cmd = [
        FFMPEG_PATH,
        "-y",
        "-i", input_path,
        "-c:v", "mjpeg",
        "-q:v", "3",
        "-c:a", "pcm_s16le",
        "-ar", "44100",
        output_path
    ]
    try:
        subprocess.run(cmd, check=True)
        print(f"✅ Convertido: {output_path}")
    except subprocess.CalledProcessError:
        print(f"❌ Error al convertir: {input_path}")

# Recorremos todos los archivos de la carpeta
for file in os.listdir(input_dir):
    if file.lower().endswith(video_exts):
        input_path = os.path.join(input_dir, file)
        base_name = os.path.splitext(file)[0]
        output_path = os.path.join(output_dir, f"{base_name}.avi")
        convert_to_mjpeg(input_path, output_path)

print("\n🎉 Conversión completada. Revisa la carpeta:")
print(output_dir)
