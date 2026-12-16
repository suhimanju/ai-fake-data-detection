"""
Registry of classification algorithms from the course (Units 1 and 2).
Add a new algorithm by writing a builder function and decorating it with @model("name"),
then list the name in configs/settings.json -> models.*_candidates.
"""
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.tree import DecisionTreeClassifier

MODELS = {}
DESCRIPTIONS = {}


def model(name, description):
    def deco(fn):
        MODELS[name] = fn
        DESCRIPTIONS[name] = description
        return fn
    return deco


@model("random_forest", "Random Forest (Unit 1 Lec 4): bagging of many decision trees on bootstrapped "
                        "samples with random feature subsets; robust on small tabular data.")
def random_forest(branch, seed, n=0):
    return make_pipeline(SimpleImputer(strategy="median", keep_empty_features=True),
                         RandomForestClassifier(n_estimators=400 if n <= 20000 else 200, min_samples_leaf=max(2, n // 10000),
                                                max_features="sqrt",
                                                class_weight="balanced", oob_score=True,
                                                random_state=seed, n_jobs=-1))


@model("decision_tree", "Decision Tree (Unit 1 Lec 3): one tree of if-then rules, depth-limited "
                        "to avoid overfitting; easiest to explain.")
def decision_tree(branch, seed, n=0):
    return make_pipeline(SimpleImputer(strategy="median", keep_empty_features=True),
                         DecisionTreeClassifier(max_depth=4, min_samples_leaf=5, class_weight="balanced",
                                                random_state=seed))


@model("logistic_regression", "Logistic Regression (Unit 2 Lec 1): sigmoid of a weighted sum, trained with "
                              "cross-entropy loss; features standardised; L2 regularisation.")
def logistic_regression(branch, seed, n=0):
    c = 0.05 if branch == "embedding" else 1.0     # stronger regularisation for 512-d embeddings
    return make_pipeline(SimpleImputer(strategy="median", keep_empty_features=True), StandardScaler(),
                         LogisticRegression(C=c, max_iter=5000, class_weight="balanced"))


@model("mlp", "Multilayer Perceptron / ANN (Unit 2 Lec 2): one hidden ReLU layer trained by "
              "back-propagation, with L2 weight penalty against overfitting.")
def mlp(branch, seed, n=0):
    hidden, alpha = ((64,), 1.0) if branch == "embedding" else ((32,), 0.1)
    return make_pipeline(SimpleImputer(strategy="median", keep_empty_features=True), StandardScaler(),
                         MLPClassifier(hidden_layer_sizes=hidden, alpha=alpha, max_iter=3000 if n <= 20000 else 300,
                                       early_stopping=n > 20000, random_state=seed))


@model("gradient_boosting", "Gradient Boosting: trees added one at a time to fix earlier errors "
                            "(optional extra, not in the default candidate list).")
def gradient_boosting(branch, seed, n=0):
    return make_pipeline(SimpleImputer(strategy="median", keep_empty_features=True),
                         GradientBoostingClassifier(n_estimators=200, max_depth=2, learning_rate=0.05,
                                                    random_state=seed))


def build(name, branch, seed, n=0):
    """n = number of training files. Big sets get lighter settings (fewer trees, larger leaves, early stopping) so
    training time and the saved model stay reasonable at 100,000 files and more."""
    if name not in MODELS:
        raise KeyError(f"Unknown model '{name}'. Available: {list(MODELS)}")
    try:
        return MODELS[name](branch, seed, n)
    except TypeError:                      # a model added by someone else with the older two-argument form
        return MODELS[name](branch, seed)
