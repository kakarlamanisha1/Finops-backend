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
        Pixel-Level Gatekeeper: Analyzes dimensions and axis-geometry.
        - Blocks small snippets/logs from using Vision API.
        - Identifies 'Large Structural Features' (Axes) of Charts.
        """
        try:
            img = cv2.imread(image_path)
            if img is None:
                return "TEXT_DOCUMENT"

            height, width = img.shape[:2]
            
            # RULE 1: Dimension Shield (Too small for a meaningful chart)
            if width < 350 or height < 350:
                logger.info(f" [Local AI] Size={width}x{height} is too small for Chart. Default: TEXT")
                return "TEXT_DOCUMENT"

            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            
            # RULE 2: Detect Structural Axes (Hough Transform with Strict Length)
            edges = cv2.Canny(gray, 50, 150, apertureSize=3)
            # We look for lines that span at least 30% of the image dimension
            min_line_len = int(max(width, height) * 0.3)
            lines = cv2.HoughLinesP(edges, 1, np.pi/180, threshold=100, 
                                   minLineLength=min_line_len, maxLineGap=15)
            
            h_lines = 0
            v_lines = 0
            
            if lines is not None:
                for line in lines:
                    coords = line[0]
                    if len(coords) == 4:
                        x1, y1, x2, y2 = coords
                        # Horizontal Line (Approx)
                        if abs(y2 - y1) < 10: h_lines += 1
                        # Vertical Line (Approx)
                        if abs(x2 - x1) < 10: v_lines += 1

            # RULE 3: Axis Intersection Confidence
            # A chart usually has at least one major horizontal and one major vertical (the axes)
            if h_lines >= 1 and v_lines >= 1:
                logger.info(f" [Local AI] High Structural Confidence (H:{h_lines}, V:{v_lines}). Route: CHART")
                return "CHART_GRAPH"
            
            # RULE 4: Texture Density Check
            _, binary = cv2.threshold(gray, 180, 255, cv2.THRESH_BINARY_INV)
            contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            
            # If thousands of tiny contours -> Dense Text. 
            if len(contours) > 1500:
                logger.info(f" [Local AI] High Density Map ({len(contours)} contours). Route: TEXT")
                return "TEXT_DOCUMENT"

            return "TEXT_DOCUMENT"
            
        except Exception as e:
            logger.error(f" [!] High-Precision Local Scan Failed: {str(e)}")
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
