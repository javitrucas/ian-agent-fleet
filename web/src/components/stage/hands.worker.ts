import { HandLandmarker } from "@mediapipe/tasks-vision";
import type { Landmarks } from "./handTracking";
import { serveModel } from "./visionRuntime";

serveModel(
  "/models/hand_landmarker.task",
  (files, setup) => HandLandmarker.createFromOptions(files, { ...setup, numHands: 2, minHandDetectionConfidence: 0.45, minHandPresenceConfidence: 0.45, minTrackingConfidence: 0.45 }),
  (model, image, stamp): Landmarks[] => model.detectForVideo(image, stamp).landmarks.map((hand) => hand.map(({ x, y }) => [x, y])),
);
