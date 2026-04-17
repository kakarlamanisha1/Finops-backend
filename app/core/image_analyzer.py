import cv2
import numpy as np
import logging
import os

logger = logging.getLogger("ImageAnalyzer")

class ImageAnalyzer:
    """
    Local Intelligence Layer: Analyzes image structural features 
    using OpenCV to classify documents without using LLM quota.
    """

    @staticmethod
    def classify_locally(image_path: str) -> str:
        """
        Heuristic-based classification using Line Detection and Contour Density.
        - Text Documents: High density of small, repetitive contours.
        - Charts/Graphs: Presence of long horizontal/vertical lines (Axes).
        """
        try:
            img = cv2.imread(image_path)
            if img is None:
                return "TEXT_DOCUMENT"

            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            
            # --- 1. Detect Lines (Looking for Axes) ---
            # Using Canny edge detection + Hough Transform
            edges = cv2.Canny(gray, 50, 150, apertureSize=3)
            lines = cv2.HoughLinesP(edges, 1, np.pi/180, threshold=100, minLineLength=100, maxLineGap=10)
            
            line_count = len(lines) if lines is not None else 0
            
            # --- 2. Detect Contours (Looking for Text Density) ---
            _, binary = cv2.threshold(gray, 150, 255, cv2.THRESH_BINARY_INV)
            contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            
            contour_count = len(contours)
            
            logger.info(f" [Local AI] Scan results: {line_count} lines, {contour_count} contours")

            # Logic: If many long lines relative to contour density -> Likely Chart
            # For 1.0 logic, we look for axes. 
            # Charts usually have > 2 major lines and lower contour-per-pixel density than text docs.
            if line_count > 5:
                logger.info(" [Local AI] Structural signature matches: CHART_GRAPH")
                return "CHART_GRAPH"
            
            return "TEXT_DOCUMENT"
            
        except Exception as e:
            logger.error(f" [!] Local Classification Failed: {str(e)}")
            return "TEXT_DOCUMENT"

    @staticmethod
    def preprocess_for_ocr(image_path: str) -> str:
        """
        Enhances image quality specifically for PaddleOCR:
        - Grayscale conversion
        - Adaptive Thresholding (removes noise)
        - Contrast enhancement
        """
        try:
            img = cv2.imread(image_path)
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            
            # Use Adaptive Thresholding to handle varying lighting
            processed = cv2.adaptiveThreshold(
                gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 11, 2
            )
            
            # Save temporary cleaned image
            ext = os.path.splitext(image_path)[1]
            processed_path = image_path.replace(ext, f"_cleaned{ext}")
            cv2.imwrite(processed_path, processed)
            
            return processed_path
        except:
            return image_path
