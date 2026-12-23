import { ObjectDetector } from "@mediapipe/tasks-vision";
import { serveModel } from "./visionRuntime";

export interface RawDetection {
  name: string;
  score: number;
  box: [number, number, number, number];
}

serveModel(
  "/models/efficientdet_lite0.tflite",
  (files, setup) => ObjectDetector.createFromOptions(files, { ...setup, scoreThreshold: 0.42, maxResults: 10 }),
  (detector, image, stamp) => {
    const { width, height } = image;
    const at = (v: number, size: number) => Math.max(0, Math.min(1000, (v / size) * 1000));
    return detector.detectForVideo(image, stamp).detections.flatMap(({ boundingBox: b, categories }): RawDetection[] => (
      b && categories[0] ? [{
        name: categories[0].categoryName, score: categories[0].score,
        box: [at(b.originY, height), at(b.originX, width), at(b.originY + b.height, height), at(b.originX + b.width, width)],
      }] : []));
  },
);
