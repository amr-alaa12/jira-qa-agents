import json
import sys
from pathlib import Path

import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.metrics import accuracy_score
import joblib

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from prototype.model.predict import MODEL_PATH as EXPORT_PATH, predict_category

MODEL_PATH = Path(__file__).resolve().parent / 'model.pkl'
DATA_PATH = Path(__file__).resolve().parent.parent / 'data' / 'requirements.csv'

def export_model(model_pipeline):
    """Saves the trained model as plain numbers for predict.py."""
    vectorizer = model_pipeline.named_steps['vectorizer']
    classifier = model_pipeline.named_steps['classifier']
    words = {
        word: {
            'idf': float(vectorizer.idf_[column]),
            'coefficients': classifier.coef_[:, column].tolist(),
        }
        for word, column in sorted(vectorizer.vocabulary_.items())
    }
    model = {
        'categories': classifier.classes_.tolist(),
        'intercepts': classifier.intercept_.tolist(),
        'words': words,
    }
    EXPORT_PATH.write_text(json.dumps(model), encoding='utf-8')

def train_model():
    """Reads the dataset, trains the model, evaluates it, and saves it."""
    # 1. Read the dataset
    df = pd.read_csv(DATA_PATH)
    print(f"Successfully loaded {len(df)} rows.")

    # 2. Split data: 80% train, 20% test
    X_train, X_test, y_train, y_test = train_test_split(
        df['text'], df['category'], test_size=0.2, random_state=42
    )

    # 3. Create pipeline (TF-IDF Vectorizer + Logistic Regression)
    model_pipeline = Pipeline([
        ('vectorizer', TfidfVectorizer()),
        ('classifier', LogisticRegression(max_iter=1000))
    ])

    # 4. Train the model
    print("Training the classifier...")
    model_pipeline.fit(X_train, y_train)

    # 5. Evaluate accuracy
    y_pred = model_pipeline.predict(X_test)
    accuracy = accuracy_score(y_test, y_pred)
    print(f"Model Accuracy: {accuracy * 100:.2f}%\n")

    # 6. Save the model
    joblib.dump(model_pipeline, MODEL_PATH)
    export_model(model_pipeline)
    print(f"Model saved to {MODEL_PATH}\n")

# This block ensures training ONLY happens when you run the file directly
if __name__ == "__main__":
    # Execute the training function
    train_model()
    
    # Test the prediction function to verify it still works
    test_input = "The page loads in under 2 seconds"
    cat, conf = predict_category(test_input)
    print("--- Prediction Test ---")
    print(f"Sentence: '{test_input}'")
    print(f"Predicted Category: {cat}")
    print(f"Confidence: {conf}")