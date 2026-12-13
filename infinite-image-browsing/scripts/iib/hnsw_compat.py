"""hnswlib 的纯 numpy 兜底实现（接口兼容子集）。

背景：``hnswlib`` 在 Windows 上没有预编译轮子，源码编译需要 MSVC 14.0 工具链；
而 IIB 只在一处用到它（``scripts/iib/topic_cluster.py::_build_hnsw_index``），
索引对象是**聚类质心**（几百到几千条），因此精确 kNN 完全够用。

本模块提供与 hnswlib 同名同签名的 ``Index``，供 ``topic_cluster`` 在
``import hnswlib`` 失败时替代。语义对齐 hnswlib 的关键点：

* ``space="cosine"`` 时返回的"距离"是 ``1 - cosine_similarity``；
* ``knn_query`` 返回 ``(labels, distances)``，二维输入返回二维结果，
  一维输入按 hnswlib 的行为当作单条查询并返回 ``(1, k)``；
* ``add_items`` 的 ``ids`` 默认为 ``0..n-1``。

只实现 IIB 实际调用的子集（Index/init_index/add_items/set_ef/knn_query），
另外补了 ``get_current_count`` / ``save_index`` / ``load_index`` 便于调试。
"""

from __future__ import annotations

from typing import Optional, Union

import numpy as np

_SUPPORTED_SPACES = ("cosine", "ip", "l2")


class Index:
    """与 ``hnswlib.Index`` 兼容的精确检索实现。"""

    def __init__(self, space: str = "l2", dim: int = 0):
        space = str(space).lower()
        if space not in _SUPPORTED_SPACES:
            raise ValueError(f"space {space!r} not supported, use one of {_SUPPORTED_SPACES}")
        self.space = space
        self.dim = int(dim)
        self._vectors: Optional[np.ndarray] = None
        self._labels: Optional[np.ndarray] = None
        self._norms: Optional[np.ndarray] = None
        self._ef = 10
        self.max_elements = 0

    # ---- 建索引（精确检索无需真实构建，仅记录参数）----
    def init_index(self, max_elements: int, ef_construction: int = 200, M: int = 16) -> None:
        self.max_elements = int(max_elements)
        self.ef_construction = int(ef_construction)
        self.M = int(M)

    def set_ef(self, ef: int) -> None:
        self._ef = int(ef)

    def add_items(
        self,
        data: Union[np.ndarray, list],
        ids: Optional[Union[np.ndarray, list]] = None,
    ) -> None:
        vectors = np.asarray(data, dtype=np.float32)
        if vectors.ndim == 1:
            vectors = vectors.reshape(1, -1)
        if self.dim and vectors.shape[1] != self.dim:
            raise ValueError(f"dimension mismatch: expected {self.dim}, got {vectors.shape[1]}")
        if self.dim == 0:
            self.dim = int(vectors.shape[1])

        labels = (
            np.arange(vectors.shape[0], dtype=np.int64)
            if ids is None
            else np.asarray(ids, dtype=np.int64).reshape(-1)
        )
        if labels.shape[0] != vectors.shape[0]:
            raise ValueError("ids length must match data length")

        self._vectors = vectors
        self._labels = labels
        if self.space == "l2":
            self._norms = None
        else:
            self._norms = _normalize_rows(vectors)

    # ---- 查询 ----
    def knn_query(
        self,
        data: Union[np.ndarray, list],
        k: int = 1,
        num_threads: int = -1,
    ) -> tuple[np.ndarray, np.ndarray]:
        if self._vectors is None or self._labels is None or not len(self._labels):
            raise RuntimeError("Cannot return results in a stage where no data point has been added.")

        queries = np.asarray(data, dtype=np.float32)
        single = queries.ndim == 1
        if single:
            queries = queries.reshape(1, -1)
        k = max(1, min(int(k), self._labels.shape[0]))

        if self.space == "l2":
            # ||q - v||^2 = ||q||^2 - 2 q·v + ||v||^2
            q_sq = np.sum(queries * queries, axis=1, keepdims=True)
            v_sq = np.sum(self._vectors * self._vectors, axis=1)[None, :]
            scores = q_sq + v_sq - 2.0 * (queries @ self._vectors.T)
            order = np.argsort(scores, axis=1)[:, :k]
            return self._labels[order], np.take_along_axis(scores, order, axis=1).astype(np.float32)

        q_norm = _normalize_rows(queries)
        sims = q_norm @ self._norms.T  # type: ignore[union-attr]
        if self.space == "cosine":
            sims = 1.0 - sims  # 与 hnswlib 的 cosine 距离语义一致
            order = np.argsort(sims, axis=1)[:, :k]
        else:  # ip：内积越大越近
            sims = -sims
            order = np.argsort(sims, axis=1)[:, :k]
        return self._labels[order], np.take_along_axis(sims, order, axis=1).astype(np.float32)

    # ---- 杂项 ----
    def get_current_count(self) -> int:
        return 0 if self._labels is None else int(self._labels.shape[0])

    def save_index(self, path: str) -> None:
        np.savez(
            path,
            vectors=self._vectors,
            labels=self._labels,
            space=np.array(self.space),
            dim=np.array(self.dim),
        )

    def load_index(self, path: str, max_elements: int = 0) -> None:
        with np.load(path, allow_pickle=False) as data:
            self._vectors = data["vectors"].astype(np.float32)
            self._labels = data["labels"].astype(np.int64)
            self.space = str(data["space"])
            self.dim = int(data["dim"])
            self._norms = None if self.space == "l2" else _normalize_rows(self._vectors)
        if max_elements:
            self.max_elements = int(max_elements)


def _normalize_rows(vectors: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    return vectors / np.maximum(norms, 1e-12)


__all__ = ["Index"]
