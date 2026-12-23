import type { RawDetection } from "./detector.worker";
import type { StageBox } from "./stageModel";
import { VisionWorker } from "./visionWorker";

/**
 * Reconocimiento de objetos dentro del navegador (MediaPipe, 80 clases): sin red, sin tokens.
 * El motor y el modelo se sirven desde Ian y solo se descargan la primera vez que hacen falta.
 */
const NAMES: Record<string, string> = {
  person: "persona", bicycle: "bicicleta", car: "coche", motorcycle: "moto", airplane: "avión", bus: "autobús",
  train: "tren", truck: "camión", boat: "barco", "traffic light": "semáforo", "fire hydrant": "boca de incendios",
  "stop sign": "señal de stop", "parking meter": "parquímetro", bench: "banco", bird: "pájaro", cat: "gato", dog: "perro",
  horse: "caballo", sheep: "oveja", cow: "vaca", elephant: "elefante", bear: "oso", zebra: "cebra", giraffe: "jirafa",
  backpack: "mochila", umbrella: "paraguas", handbag: "bolso", tie: "corbata", suitcase: "maleta", frisbee: "frisbee",
  skis: "esquís", snowboard: "tabla de nieve", "sports ball": "pelota", kite: "cometa", "baseball bat": "bate",
  "baseball glove": "guante de béisbol", skateboard: "monopatín", surfboard: "tabla de surf", "tennis racket": "raqueta",
  bottle: "botella", "wine glass": "copa", cup: "taza", fork: "tenedor", knife: "cuchillo", spoon: "cuchara", bowl: "cuenco",
  banana: "plátano", apple: "manzana", sandwich: "bocadillo", orange: "naranja", broccoli: "brócoli", carrot: "zanahoria",
  "hot dog": "perrito caliente", pizza: "pizza", donut: "dónut", cake: "tarta", chair: "silla", couch: "sofá",
  "potted plant": "planta", bed: "cama", "dining table": "mesa", toilet: "váter", tv: "pantalla", laptop: "portátil",
  mouse: "ratón", remote: "mando", keyboard: "teclado", "cell phone": "móvil", microwave: "microondas", oven: "horno",
  toaster: "tostadora", sink: "fregadero", refrigerator: "nevera", book: "libro", clock: "reloj", vase: "jarrón",
  scissors: "tijeras", "teddy bear": "peluche", "hair drier": "secador", toothbrush: "cepillo de dientes",
};

const detector = new VisionWorker<RawDetection[]>(
  () => new Worker(new URL("./detector.worker.ts", import.meta.url), { type: "module" }), 640,
);

export async function detectObjects(source: HTMLVideoElement | HTMLImageElement): Promise<StageBox[]> {
  const found = (await detector.run(source))?.result ?? [];
  return found.map(({ name, score, box }) => ({ label: `${NAMES[name] ?? name} ${Math.round(score * 100)} %`, box }));
}
