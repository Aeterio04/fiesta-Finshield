"""Membership Inference Attack (MIA) evaluator + controlled overfit stress test (PRD §12.5).

Design reference: docs/general/ml2_day3_experiment_designs.md#e5.
Measures black-box distinguishability between training members and held-out non-members.
An attack AUC near 0.50 indicates weak discriminative power for THIS attack only — it does
not prove zero information leakage against all possible attacks.
"""

from __future__ import annotations

from typing import Any

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score, roc_curve
from sklearn.model_selection import StratifiedKFold
import torch
from torch.utils.data import DataLoader, TensorDataset

from ml.models.global_mlp import GlobalMLP, build_loss_fn, get_clean_state_dict


def build_mia_attack_features(probs: np.ndarray, y_true: np.ndarray) -> np.ndarray:
    """Compute per-example black-box attack features from model probabilities and labels.

    Columns:
      0. predicted probability p
      1. prediction confidence max(p, 1 - p)
      2. binary cross-entropy loss (clipped)
      3. absolute logit distance |logit(p)|
    """
    p = np.clip(np.asarray(probs, dtype=np.float64).reshape(-1), 1.0e-12, 1.0 - 1.0e-12)
    y = np.asarray(y_true, dtype=np.float64).reshape(-1)
    if p.shape[0] != y.shape[0]:
        raise ValueError("Shape mismatch between probs and y_true.")
    conf = np.maximum(p, 1.0 - p)
    bce = -(y * np.log(p) + (1.0 - y) * np.log(1.0 - p))
    abs_logit = np.abs(np.log(p / (1.0 - p)))
    return np.column_stack([p, conf, bce, abs_logit])


def _tpr_at_fpr(y_true: np.ndarray, scores: np.ndarray, target_fpr: float) -> float:
    fpr, tpr, _ = roc_curve(y_true, scores)
    valid = np.where(fpr <= float(target_fpr))[0]
    if valid.size == 0:
        return 0.0
    return float(tpr[valid[-1]])


def evaluate_membership_inference(
    member_probs: np.ndarray,
    member_labels: np.ndarray,
    nonmember_probs: np.ndarray,
    nonmember_labels: np.ndarray,
    seed: int = 42,
    n_folds: int = 5,
) -> dict[str, Any]:
    """Run unsupervised loss-threshold + 5-fold LR shadow-score MIA attacks.

    Reports overall attack metrics AND positive-laundering-only MIA AUC (PRD §12.5).
    """
    m_feat = build_mia_attack_features(member_probs, member_labels)
    nm_feat = build_mia_attack_features(nonmember_probs, nonmember_labels)

    X = np.vstack([m_feat, nm_feat])
    y_mem = np.concatenate(
        [np.ones(m_feat.shape[0], dtype=np.int32), np.zeros(nm_feat.shape[0], dtype=np.int32)]
    )
    y_class = np.concatenate(
        [
            np.asarray(member_labels, dtype=np.int32).reshape(-1),
            np.asarray(nonmember_labels, dtype=np.int32).reshape(-1),
        ]
    )

    # 1. Unsupervised loss-threshold attack (lower loss => more likely training member).
    loss_score = -X[:, 2]
    loss_attack_auc = float(roc_auc_score(y_mem, loss_score))
    loss_tpr_1 = _tpr_at_fpr(y_mem, loss_score, 0.01)
    loss_tpr_5 = _tpr_at_fpr(y_mem, loss_score, 0.05)

    # 2. Out-of-fold Logistic Regression meta-attacker over all 4 attack features.
    folds = min(int(n_folds), int((y_mem == 1).sum()), int((y_mem == 0).sum()))
    oof_scores = np.zeros(y_mem.shape[0], dtype=np.float64)
    if folds >= 2:
        skf = StratifiedKFold(n_splits=folds, shuffle=True, random_state=int(seed))
        for tr_idx, va_idx in skf.split(X, y_mem):
            mu = X[tr_idx].mean(axis=0)
            sd = np.where(X[tr_idx].std(axis=0) < 1.0e-8, 1.0, X[tr_idx].std(axis=0))
            clf = LogisticRegression(C=1.0, solver="lbfgs", max_iter=1000, random_state=int(seed))
            clf.fit((X[tr_idx] - mu) / sd, y_mem[tr_idx])
            oof_scores[va_idx] = clf.predict_proba((X[va_idx] - mu) / sd)[:, 1]
    else:
        oof_scores = loss_score

    lr_attack_auc = float(roc_auc_score(y_mem, oof_scores))
    lr_tpr_1 = _tpr_at_fpr(y_mem, oof_scores, 0.01)
    lr_tpr_5 = _tpr_at_fpr(y_mem, oof_scores, 0.05)

    # 3. Positive-laundering-only slice (PRD §12.5).
    pos_mask = y_class == 1
    pos_mem_count = int(((y_mem == 1) & pos_mask).sum())
    pos_nonmem_count = int(((y_mem == 0) & pos_mask).sum())
    pos_loss_auc: float | None = None
    pos_lr_auc: float | None = None
    if pos_mem_count >= 10 and pos_nonmem_count >= 10:
        pos_loss_auc = float(roc_auc_score(y_mem[pos_mask], loss_score[pos_mask]))
        pos_lr_auc = float(roc_auc_score(y_mem[pos_mask], oof_scores[pos_mask]))

    return {
        "member_count": int(m_feat.shape[0]),
        "nonmember_count": int(nm_feat.shape[0]),
        "member_mean_loss": float(m_feat[:, 2].mean()),
        "nonmember_mean_loss": float(nm_feat[:, 2].mean()),
        "loss_gap_nonmem_minus_mem": float(nm_feat[:, 2].mean() - m_feat[:, 2].mean()),
        "loss_attack_auc": loss_attack_auc,
        "loss_attack_tpr_at_1pct_fpr": loss_tpr_1,
        "loss_attack_tpr_at_5pct_fpr": loss_tpr_5,
        "lr_attack_auc": lr_attack_auc,
        "lr_attack_tpr_at_1pct_fpr": lr_tpr_1,
        "lr_attack_tpr_at_5pct_fpr": lr_tpr_5,
        "positive_only": {
            "member_positives": pos_mem_count,
            "nonmember_positives": pos_nonmem_count,
            "loss_attack_auc": pos_loss_auc,
            "lr_attack_auc": pos_lr_auc,
        },
        "disclaimer": (
            "An attack AUC near 0.50 indicates weak discriminative power for this attack only; "
            "it does not prove zero information leakage against all possible attacks."
        ),
    }


def train_overfit_stress_model(
    X_subset: np.ndarray,
    y_subset: np.ndarray,
    epochs: int = 120,
    lr: float = 5.0e-3,
    batch_size: int = 64,
    seed: int = 42,
) -> tuple[dict[str, torch.Tensor], np.ndarray]:
    """Train an intentionally memorizing GlobalMLP (dropout=0.0) on a small real subset.

    Used strictly as a positive-control stress test confirming the MIA detector catches
    real overfitting/memorization when present (PRD §12.5).
    """
    torch.manual_seed(int(seed))
    x_t = torch.as_tensor(np.asarray(X_subset, dtype=np.float32))
    y_t = torch.as_tensor(np.asarray(y_subset, dtype=np.float32)).view(-1)
    model = GlobalMLP(input_dim=int(x_t.shape[1]), dropout=0.0)
    # Use unweighted BCE so the overfit control minimizes per-example loss uniformly across both classes.
    loss_fn = torch.nn.BCEWithLogitsLoss()
    optimizer = torch.optim.Adam(model.parameters(), lr=float(lr))

    ds = TensorDataset(x_t, y_t)
    gen = torch.Generator()
    gen.manual_seed(int(seed))
    loader = DataLoader(ds, batch_size=min(int(batch_size), len(ds)), shuffle=True, generator=gen)

    model.train()
    for _ in range(int(epochs)):
        for bx, by in loader:
            optimizer.zero_grad()
            loss = loss_fn(model(bx), by.view(-1, 1))
            loss.backward()
            optimizer.step()

    model.eval()
    with torch.no_grad():
        train_probs = torch.sigmoid(model(x_t)).numpy().reshape(-1).astype(np.float64)
    return get_clean_state_dict(model), train_probs
