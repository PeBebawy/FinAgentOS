"""The kernel input model: explicit datasets over a chart of accounts.

The kernel never imports, parses or guesses where data came from (that is
B4's ``ingest``).  Its inputs are *explicit datasets*: an immutable set of
rows, each carrying the account, the period, the exact minor-unit amount and
its evidence (the import batch id, the source row id and the source SHA-256
of the file it came from).  PRD §7.6 requires that every computed value can
be traced to its import batch, its source row ids and the model version, so
the lineage travels with the row from the moment it enters the kernel.

Dataset kinds
-------------

* ``actual`` — the imported actuals of a period.
* ``budget`` — the budget (annual, phased to months by B4).
* ``scenario`` — a named scenario dataset.

Datasets are **never combined silently** (PRD §7.3): a dataset carries a
label the caller chose, and the comparison basis of a variance is resolved
by label or by kind — by kind only when exactly one dataset of that kind
exists.  Two ``budget`` datasets make a kind-based lookup ambiguous and the
kernel refuses it (see :mod:`finagentos.kernel.errors`).
"""

from __future__ import annotations

import decimal
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from finagentos.data.reader import WorkspaceReader
from finagentos.domain.accounts import Account
from finagentos.domain.currency import Currency
from finagentos.domain.errors import InvalidPeriodError
from finagentos.domain.money import Money
from finagentos.domain.periods import Period
from finagentos.kernel.errors import (
    AmbiguousDatasetError,
    CurrencyConsistencyError,
    DataIntegrityError,
    DuplicateDatasetLabelError,
    InvalidComparisonBasisError,
    UnknownAccountError,
    UnknownBatchError,
    UnknownDatasetError,
)

__all__ = [
    "DATASET_KINDS",
    "DATASET_KIND_ACTUAL",
    "DATASET_KIND_BUDGET",
    "DATASET_KIND_SCENARIO",
    "Dataset",
    "DriverAssumption",
    "KernelLineage",
    "KernelRow",
    "Snapshot",
    "build_snapshot",
    "resolve_dataset",
]

#: Dataset kind of the imported actuals (the storage ``kind`` column may
#: carry the plural ``actuals``; both normalise to ``actual``).
DATASET_KIND_ACTUAL: Final[str] = "actual"
#: Dataset kind of the budget.
DATASET_KIND_BUDGET: Final[str] = "budget"
#: Dataset kind of a named scenario.
DATASET_KIND_SCENARIO: Final[str] = "scenario"

#: Every dataset kind the kernel accepts.
DATASET_KINDS: Final[frozenset[str]] = frozenset(
    {DATASET_KIND_ACTUAL, DATASET_KIND_BUDGET, DATASET_KIND_SCENARIO}
)

#: Storage ``import_batch.kind`` values accepted by the adapter, normalised.
_STORAGE_KINDS: Final[dict[str, str]] = {
    "actual": DATASET_KIND_ACTUAL,
    "actuals": DATASET_KIND_ACTUAL,
    "budget": DATASET_KIND_BUDGET,
    "scenario": DATASET_KIND_SCENARIO,
}


def _normalise_dimensions(value: object) -> tuple[tuple[str, str], ...]:
    """Return dimension pairs as a sorted, immutable tuple.

    Only *available* dimension values are kept.  A JSON ``null`` and an
    empty string mean the dimension is **missing**, not that it carries an
    empty value, so they are omitted from the result.  Keys are unique and
    sorted, which makes the tuple independent of import or dictionary order
    and lets a caller distinguish a missing key (absent) from an available
    value (present, non-empty).
    """
    if value is None:
        return ()
    if isinstance(value, Mapping):
        raw_items: Iterable[object] = value.items()
    elif isinstance(value, (list, tuple)):
        raw_items = value
    else:
        raise ValueError(
            f"dimensions must be a mapping or a sequence of pairs, got {type(value).__name__}"
        )
    pairs: dict[str, str] = {}
    for item in raw_items:
        if not isinstance(item, (tuple, list)) or len(item) != 2:
            raise ValueError(f"each dimension must be a (name, value) pair, got {item!r}")
        key, dimension_value = item
        if not isinstance(key, str) or not key.strip():
            raise ValueError(f"dimension name must be a non-empty string, got {key!r}")
        if dimension_value is None or dimension_value == "":
            continue
        if not isinstance(dimension_value, str):
            raise ValueError(
                f"dimension {key!r} must carry a string value or be missing, "
                f"got {type(dimension_value).__name__}"
            )
        if key in pairs:
            raise ValueError(f"dimension {key!r} appears more than once")
        pairs[key] = dimension_value
    return tuple(sorted(pairs.items()))


@dataclass(frozen=True, slots=True)
class KernelRow:
    """One imported value as the kernel sees it.

    Args:
        account_id: the account code the row is booked against.  A *derived*
            account is refused here: the kernel computes derived subtotals
            itself and an entered derived value would double-count them.
        period_id: the ``YYYY-MM`` period of the row.
        currency: the ISO 4217 code of the amount.  Every row of a snapshot
            must carry the workspace currency.
        amount_minor: the exact amount in integer minor units, signed by the
            economic direction of the account (PRD §7.3).
        row_id: the stable source row id, for lineage.
        batch_id: the import batch the row belongs to, for lineage.
        source_sha256: the SHA-256 of the source file, when known.
        dimensions: the row's imported dimension values (e.g. cost centre,
            vendor) as sorted ``(name, value)`` pairs.  Missing dimensions
            are absent from the tuple; they are never invented as an empty
            string.  Dimensions never participate in a financial
            calculation — they travel as evidence for drill-through.
    """

    account_id: str
    period_id: str
    currency: str
    amount_minor: int
    row_id: str
    batch_id: str
    source_sha256: str | None = None
    dimensions: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        """Normalise the dimensions into a sorted, immutable tuple."""
        object.__setattr__(self, "dimensions", _normalise_dimensions(self.dimensions))


@dataclass(frozen=True, slots=True)
class Dataset:
    """One explicitly selected dataset of kernel rows.

    A dataset is one *kind* (actual, budget or scenario) under one *label*
    the caller chose.  It is never a mix of kinds, and two datasets never
    share a label.
    """

    label: str
    kind: str
    rows: tuple[KernelRow, ...]

    def __post_init__(self) -> None:
        """Validate the label and the kind."""
        if not isinstance(self.label, str) or not self.label.strip():
            raise ValueError("dataset label must be a non-empty string")
        if self.kind not in DATASET_KINDS:
            raise ValueError(
                f"dataset kind must be one of {sorted(DATASET_KINDS)}, got {self.kind!r}"
            )


@dataclass(frozen=True, slots=True)
class DriverAssumption:
    """One driver assumption: an exact quantity and rate for one line.

    A rate/volume decomposition (PRD §7.5) needs four inputs — the
    quantity and the rate of the actual side and of the comparison basis.
    Each assumption is bound to **one dataset label**, so actual and budget
    drivers are never combined silently, exactly like rows.

    Args:
        assumption_id: the stable id of the assumption, for lineage.
        dataset_label: the dataset (``actual``, a budget label, ...) the
            assumption describes.
        account_id: the account code the assumption belongs to.  A *derived*
            account is refused: subtotals are computed by the kernel.
        period_id: the ``YYYY-MM`` period the assumption applies to.
        quantity: the exact, unrounded quantity (``q``).  It may be zero or
            negative; a binary float, ``NaN`` and infinity are rejected.
        rate: the exact rate per unit (``r``) in the snapshot currency.  It
            may be finer than the minor unit (e.g. ``0.375`` EUR per unit)
            and it may be negative.
        unit: the unit the quantity is counted in (e.g. ``"units"``).
    """

    assumption_id: str
    dataset_label: str
    account_id: str
    period_id: str
    quantity: Decimal
    rate: Money
    unit: str

    def __post_init__(self) -> None:
        """Validate the identifiers and normalise the quantity."""
        for name in ("assumption_id", "dataset_label", "account_id", "period_id", "unit"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"driver assumption {name} must be a non-empty string")
        quantity = _exact_decimal(self.quantity, "driver quantity")
        object.__setattr__(self, "quantity", quantity)
        if not isinstance(self.rate, Money):
            raise ValueError(f"driver rate must be a Money amount, got {type(self.rate).__name__}")


def _exact_decimal(value: object, what: str) -> Decimal:
    """Return ``value`` as a finite, exact decimal, refusing binary floats."""
    if isinstance(value, (bool, float)):
        raise ValueError(f"{what} must be a Decimal or int; binary floating point is not allowed")
    if isinstance(value, int):
        return Decimal(value)
    if not isinstance(value, Decimal):
        raise ValueError(f"{what} must be a Decimal, got {type(value).__name__}")
    if not value.is_finite():
        raise ValueError(f"{what} must be finite, got {value!r}")
    if value.is_zero() and value.is_signed():
        return -value
    return value


@dataclass(frozen=True, slots=True)
class KernelLineage:
    """The evidence chain of one computed kernel value."""

    model_version: str
    batch_ids: tuple[str, ...]
    row_ids: tuple[str, ...]
    source_sha256s: tuple[str, ...]
    account_id: str | None
    formula: str

    def merged_with(self, other: KernelLineage) -> KernelLineage:
        """Return the union of two lineages, in deterministic order."""
        return KernelLineage(
            model_version=self.model_version,
            batch_ids=tuple(sorted(set(self.batch_ids) | set(other.batch_ids))),
            row_ids=tuple(sorted(set(self.row_ids) | set(other.row_ids))),
            source_sha256s=tuple(sorted(set(self.source_sha256s) | set(other.source_sha256s))),
            account_id=self.account_id if self.account_id is not None else other.account_id,
            formula=f"({self.formula}) + ({other.formula})"
            if self.formula != other.formula
            else self.formula,
        )


@dataclass(frozen=True, slots=True)
class AccountValue:
    """One aggregated ``(account, period)`` value inside one dataset."""

    account_id: str
    period_id: str
    value: Money
    lineage: KernelLineage


@dataclass(frozen=True, slots=True)
class Snapshot:
    """An immutable, in-memory model snapshot (ARCHITECTURE.md §7).

    The kernel's pure functions (:func:`pnl_lines`, :func:`variance_lines`)
    read this object; nothing here touches the clock, the network or a
    database handle.
    """

    accounts: tuple[Account, ...]
    currency: Currency
    datasets: tuple[Dataset, ...]
    actual_label: str
    comparison_basis: str
    model_version: str
    drivers: tuple[DriverAssumption, ...]
    _values: dict[tuple[str, str, str], AccountValue]
    _driver_map: dict[tuple[str, str, str], DriverAssumption]

    def account(self, account_id: str) -> Account:
        """Return the account definition for ``account_id``."""
        for account in self.accounts:
            if account.code == account_id:
                return account
        raise UnknownAccountError(f"account {account_id!r} is not in the chart of accounts")

    def driver(
        self, dataset_label: str, account_id: str, period_id: str
    ) -> DriverAssumption | None:
        """Return the driver assumption of one line in one dataset, or ``None``.

        Missing drivers are ``None``, never a zero quantity or a zero rate:
        a decomposition may not treat a missing assumption as data.
        """
        return self._driver_map.get((dataset_label, account_id, period_id))

    def leaf_accounts(self) -> tuple[Account, ...]:
        """Return the accounts the P&L reads, in statement order.

        Derived accounts are excluded: their values are computed by the
        kernel, never read from a dataset.
        """
        return tuple(account for account in self.accounts if not account.derived)

    def derived_accounts(self) -> tuple[Account, ...]:
        """Return the derived accounts of the chart, in statement order."""
        return tuple(account for account in self.accounts if account.derived)

    def dataset(self, label: str) -> Dataset:
        """Return the dataset with exactly this label.

        Raises:
            InvalidComparisonBasisError: no dataset carries the label.
        """
        for dataset in self.datasets:
            if dataset.label == label:
                return dataset
        raise AmbiguousDatasetError(f"no dataset labelled {label!r} in the snapshot")

    def basis(self, name: str) -> Dataset:
        """Resolve a comparison basis by label or by kind.

        A name that is a dataset label resolves directly.  Otherwise the name
        is read as a *kind* (``actual``, ``budget``, ``scenario``) and must
        match exactly one dataset; two datasets of the same kind make the
        kind lookup ambiguous and the caller must pass the label instead.
        """
        dataset = next((item for item in self.datasets if item.label == name), None)
        if dataset is not None:
            return dataset
        matching = [item for item in self.datasets if item.kind == name]
        if not matching:
            raise AmbiguousDatasetError(
                f"comparison basis {name!r} matches no dataset label or kind"
            )
        if len(matching) > 1:
            raise AmbiguousDatasetError(
                f"comparison basis {name!r} matches {len(matching)} datasets "
                f"({', '.join(sorted(item.label for item in matching))}); "
                "pass an explicit dataset label"
            )
        return matching[0]

    def value(self, dataset_label: str, account_id: str, period_id: str) -> AccountValue | None:
        """Return the aggregated value of one account in one period, or ``None``."""
        return self._values.get((dataset_label, account_id, period_id))


def _validate_row(row: KernelRow, accounts: dict[str, Account], currency: Currency) -> None:
    """Validate one kernel row against the chart and the snapshot currency."""
    if not isinstance(row.account_id, str) or not row.account_id:
        raise ValueError("kernel row needs a non-empty account id")
    if not isinstance(row.batch_id, str) or not row.batch_id:
        raise ValueError("kernel row needs a non-empty batch id")
    if not isinstance(row.row_id, str) or not row.row_id:
        raise ValueError("kernel row needs a non-empty source row id")
    if isinstance(row.amount_minor, bool) or not isinstance(row.amount_minor, int):
        raise ValueError(
            f"row {row.row_id!r} amount must be integer minor units, got {row.amount_minor!r}"
        )
    if row.currency != currency.code:
        raise CurrencyConsistencyError(
            f"row {row.row_id!r} carries {row.currency} but the snapshot currency is "
            f"{currency.code}; the kernel never combines currencies"
        )
    try:
        Period.from_key(row.period_id)
    except InvalidPeriodError as error:
        raise ValueError(f"row {row.row_id!r}: {error}") from error
    account = accounts.get(row.account_id)
    if account is None:
        raise UnknownAccountError(
            f"row {row.row_id!r} references account {row.account_id!r}, "
            "which is not in the chart of accounts"
        )
    if account.derived:
        raise DataIntegrityError(
            f"row {row.row_id!r} books {row.amount_minor} against derived account "
            f"{row.account_id!r}; derived subtotals are computed by the kernel and "
            "an entered derived value would double-count them"
        )


def _validate_driver(
    driver: DriverAssumption,
    accounts: dict[str, Account],
    labels: set[str],
    currency: Currency,
) -> None:
    """Validate one driver assumption against the chart and the snapshot."""
    if driver.dataset_label not in labels:
        raise UnknownDatasetError(
            f"driver assumption {driver.assumption_id!r} names dataset "
            f"{driver.dataset_label!r}, which the snapshot does not hold"
        )
    try:
        Period.from_key(driver.period_id)
    except InvalidPeriodError as error:
        raise ValueError(f"driver assumption {driver.assumption_id!r}: {error}") from error
    account = accounts.get(driver.account_id)
    if account is None:
        raise UnknownAccountError(
            f"driver assumption {driver.assumption_id!r} references account "
            f"{driver.account_id!r}, which is not in the chart of accounts"
        )
    if account.derived:
        raise DataIntegrityError(
            f"driver assumption {driver.assumption_id!r} targets derived account "
            f"{driver.account_id!r}; subtotals are computed by the kernel and carry no drivers"
        )
    if driver.rate.currency != currency:
        raise CurrencyConsistencyError(
            f"driver assumption {driver.assumption_id!r} carries {driver.rate.currency.code} "
            f"but the snapshot currency is {currency.code}; the kernel never combines currencies"
        )


def _aggregate(
    dataset: Dataset,
    accounts: dict[str, Account],
    currency: Currency,
    model_version: str,
) -> dict[tuple[str, str], AccountValue]:
    """Aggregate one dataset into ``(account, period)`` values.

    Two integrity rules are enforced here (PRD §7.6):

    * rows of one ``(account, period)`` group that come from *different*
      import batches are refused with :class:`AmbiguousDatasetError` — a
      superseded re-import must never be silently added to the batch it
      replaced (double-counting);
    * within one batch, several rows for the same account and period are
      legitimate detail rows and are summed exactly, with every source row
      id preserved in the lineage.
    """
    grouped: dict[tuple[str, str], list[KernelRow]] = {}
    for row in dataset.rows:
        _validate_row(row, accounts, currency)
        grouped.setdefault((row.account_id, row.period_id), []).append(row)

    values: dict[tuple[str, str], AccountValue] = {}
    for (account_id, period_id), group in grouped.items():
        ordered = sorted(group, key=lambda item: item.row_id)
        batch_ids = {row.batch_id for row in ordered}
        if len(batch_ids) > 1:
            raise AmbiguousDatasetError(
                f"dataset {dataset.label!r}: account {account_id} in {period_id} has rows "
                f"in {len(batch_ids)} import batches ({', '.join(sorted(batch_ids))}); "
                "select the intended batch explicitly instead of combining them"
            )
        row_ids = tuple(row.row_id for row in ordered)
        sha256s = tuple(sorted({row.source_sha256 for row in ordered if row.source_sha256}))
        total: Money | None = None
        for row in ordered:
            amount = Money.from_minor_units(row.amount_minor, currency)
            total = amount if total is None else total + amount
        if total is None:  # pragma: no cover - the group is never empty
            raise DataIntegrityError(f"empty row group for {account_id} in {period_id}")
        lineage = KernelLineage(
            model_version=model_version,
            batch_ids=tuple(sorted(batch_ids)),
            row_ids=row_ids,
            source_sha256s=sha256s,
            account_id=account_id,
            formula=f"sum of {len(ordered)} import row(s) for {account_id} in {period_id}",
        )
        values[(account_id, period_id)] = AccountValue(
            account_id=account_id,
            period_id=period_id,
            value=total,
            lineage=lineage,
        )
    return values


def _resolve_label(
    datasets: tuple[Dataset, ...], kind: str, explicit: str | None, role: str
) -> str:
    """Return the dataset label that plays ``role`` (``actual`` or the basis).

    A dataset whose label equals the kind name (``actual``, ``budget``)
    resolves directly; otherwise the kind must match exactly one dataset.
    """
    if explicit is not None:
        if not any(item.label == explicit for item in datasets):
            raise AmbiguousDatasetError(f"{role} dataset label {explicit!r} does not exist")
        return explicit
    direct = next((item.label for item in datasets if item.label == kind), None)
    if direct is not None:
        return direct
    matching = [item.label for item in datasets if item.kind == kind]
    if len(matching) == 1:
        return matching[0]
    if not matching:
        raise AmbiguousDatasetError(f"the snapshot holds no {role} dataset; pass an explicit label")
    raise AmbiguousDatasetError(
        f"{kind} datasets are ambiguous ({', '.join(sorted(matching))}); "
        f"pass an explicit {role} label"
    )


def build_snapshot(
    *,
    accounts: tuple[Account, ...],
    currency: Currency,
    datasets: tuple[Dataset, ...],
    model_version: str,
    actual_label: str | None = None,
    comparison_basis: str | None = None,
    drivers: tuple[DriverAssumption, ...] = (),
) -> Snapshot:
    """Build an immutable kernel snapshot from explicit datasets.

    Args:
        accounts: the chart of accounts.  The kernel computes derived
            subtotals itself; entered values against derived accounts are
            refused.
        currency: the single workspace currency (PRD §7.1).
        datasets: the explicitly selected datasets.  Labels are unique; a
            dataset is never a mix of kinds.
        model_version: the model version recorded in the lineage of every
            computed value.
        actual_label: the dataset that holds the actuals; defaults to the
            sole ``actual`` dataset and must be explicit when two exist.
        comparison_basis: the dataset label (or kind) variances compare
            against, defaulting to the sole ``budget`` dataset.
        drivers: the driver assumptions (PRD §7.5), each bound to one
            dataset label, one account and one period.  At most one
            assumption may exist per ``(dataset, account, period)``.

    Raises:
        DuplicateDatasetLabelError: two datasets carry the same label.
        CurrencyConsistencyError: a row or a driver rate carries another
            currency.
        UnknownDatasetError: a driver assumption names an unknown dataset.
        UnknownAccountError / DataIntegrityError / AmbiguousDatasetError: a
            row or a driver assumption violates the chart or the integrity
            rules.
    """
    if not datasets:
        raise ValueError("a snapshot needs at least one dataset")
    by_code = {account.code: account for account in accounts}
    if len(by_code) != len(accounts):
        raise ValueError("the chart of accounts contains duplicate account codes")
    labels = [dataset.label for dataset in datasets]
    if len(set(labels)) != len(labels):
        raise DuplicateDatasetLabelError(f"dataset labels are not unique: {sorted(labels)}")
    if comparison_basis is None:
        budget_labels = [item.label for item in datasets if item.kind == DATASET_KIND_BUDGET]
        if len(budget_labels) != 1:
            raise InvalidComparisonBasisError(
                "comparison_basis is required when the snapshot does not hold "
                "exactly one budget dataset"
            )
        comparison_basis = budget_labels[0]
    resolved_actual = _resolve_label(datasets, DATASET_KIND_ACTUAL, actual_label, "actual")
    resolved_basis = _resolve_label(
        datasets, comparison_basis, comparison_basis, "comparison basis"
    )

    values: dict[tuple[str, str, str], AccountValue] = {}
    for dataset in datasets:
        aggregated = _aggregate(dataset, by_code, currency, model_version)
        for (account_id, period_id), account_value in aggregated.items():
            values[(dataset.label, account_id, period_id)] = account_value

    driver_map: dict[tuple[str, str, str], DriverAssumption] = {}
    for driver in drivers:
        _validate_driver(driver, by_code, set(labels), currency)
        key = (driver.dataset_label, driver.account_id, driver.period_id)
        if key in driver_map:
            raise DataIntegrityError(
                f"two driver assumptions ({driver_map[key].assumption_id!r}, "
                f"{driver.assumption_id!r}) describe {driver.account_id} in "
                f"{driver.period_id} of dataset {driver.dataset_label!r}; select one explicitly"
            )
        driver_map[key] = driver

    return Snapshot(
        accounts=tuple(accounts),
        currency=currency,
        datasets=tuple(datasets),
        actual_label=resolved_actual,
        comparison_basis=resolved_basis,
        model_version=model_version,
        drivers=tuple(
            sorted(drivers, key=lambda item: (item.dataset_label, item.account_id, item.period_id))
        ),
        _values=values,
        _driver_map=driver_map,
    )


def resolve_dataset(snapshot: Snapshot, name: str) -> Dataset:
    """Resolve a dataset by label or, unambiguously, by kind."""
    return snapshot.basis(name)


def _dimensions_from_json(text: str, row_id: str) -> tuple[tuple[str, str], ...]:
    """Parse the canonical ``dimension_json`` of one storage row.

    The storage layer keeps dimensions as a canonical JSON object.  This
    adapter never guesses a dimension: a malformed object or a non-string
    value is refused with the source row id, and null/empty values stay
    missing (see :func:`_normalise_dimensions`).
    """
    if not text:
        return ()
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError(f"row {row_id!r} carries invalid dimension_json: {error}") from error
    if not isinstance(raw, dict):
        raise ValueError(f"row {row_id!r} dimension_json must be a JSON object")
    try:
        return _normalise_dimensions(raw)
    except ValueError as error:
        raise ValueError(f"row {row_id!r}: {error}") from error


def snapshot_from_reader(
    reader: WorkspaceReader,
    *,
    dataset_batches: Mapping[str, str],
    actual_label: str | None = None,
    comparison_basis: str | None = None,
    include_drivers: bool = True,
) -> Snapshot:
    """Build a kernel snapshot from explicitly selected import batches.

    This is the storage-side adapter of the kernel: it reads the chart, the
    workspace currency and the accepted import rows of the batches the
    caller selected — one batch per dataset label.  The selection is
    explicit by construction: the caller names the batch ids, so the kernel
    never combines actual, budget or scenario datasets silently (PRD §7.3).

    Args:
        reader: the read-only workspace interface.
        dataset_batches: mapping of dataset label to import batch id, e.g.
            ``{"actual": "B1", "budget": "B2"}``.  A batch id may appear in
            at most one dataset.
        comparison_basis: explicit comparison basis; defaults to the sole
            ``budget`` dataset.

    Raises:
        UnknownBatchError: a selected batch does not exist.
        ValueError: the same batch appears in two datasets.
        CurrencyConsistencyError: a row carries another currency than the
            workspace currency.
    """
    if len(set(dataset_batches.values())) != len(dataset_batches):
        raise ValueError("an import batch may be selected for at most one dataset")
    id_to_code = reader.account_id_codes()
    accounts = tuple(reader.accounts())
    config = reader.workspace_config()
    currency = config.currency
    model_version = config.model_version

    datasets: list[Dataset] = []
    for label in sorted(dataset_batches):
        batch_id = dataset_batches[label]
        batch = reader.batch(batch_id)
        if batch is None:
            raise UnknownBatchError(f"import batch {batch_id!r} does not exist")
        if batch.kind not in _STORAGE_KINDS:
            raise ValueError(
                f"import batch {batch_id!r} has kind {batch.kind!r}; "
                f"expected one of {sorted(_STORAGE_KINDS)}"
            )
        kind = _STORAGE_KINDS[batch.kind]
        rows: list[KernelRow] = []
        for row in reader.import_rows(batch_id):
            if row.row_status != "accepted":
                continue
            code = id_to_code.get(row.account_id)
            if code is None:
                raise UnknownAccountError(
                    f"row {row.row_id!r} references account id {row.account_id!r}, "
                    "which is not in the chart of accounts"
                )
            rows.append(
                KernelRow(
                    account_id=code,
                    period_id=row.period_id,
                    currency=row.currency,
                    amount_minor=row.amount_minor,
                    row_id=row.row_id,
                    batch_id=batch_id,
                    source_sha256=batch.source_sha256,
                    dimensions=_dimensions_from_json(row.dimension_json, row.row_id),
                )
            )
        datasets.append(Dataset(label=label, kind=kind, rows=tuple(rows)))

    drivers: list[DriverAssumption] = []
    if include_drivers:
        for record in reader.driver_assumptions():
            if record.driver_key not in dataset_batches:
                # A driver for an unselected dataset is not part of this
                # snapshot; it is not silently attached to another dataset.
                continue
            if record.rate_minor is None:
                raise ValueError(
                    f"driver assumption {record.id!r} has no rate and cannot be "
                    "used for a rate/volume decomposition"
                )
            code = id_to_code.get(record.account_id)
            if code is None:
                raise UnknownAccountError(
                    f"driver assumption {record.id!r} references account id "
                    f"{record.account_id!r}, which is not in the chart of accounts"
                )
            try:
                quantity = Decimal(record.quantity_text)
            except decimal.InvalidOperation as error:
                raise ValueError(
                    f"driver assumption {record.id!r} carries a non-decimal quantity "
                    f"{record.quantity_text!r}"
                ) from error
            drivers.append(
                DriverAssumption(
                    assumption_id=record.id,
                    dataset_label=record.driver_key,
                    account_id=code,
                    period_id=record.period_scope,
                    quantity=quantity,
                    rate=Money.from_minor_units(record.rate_minor, currency),
                    unit=record.unit or "units",
                )
            )

    return build_snapshot(
        accounts=accounts,
        currency=currency,
        datasets=tuple(datasets),
        model_version=model_version,
        actual_label=actual_label,
        comparison_basis=comparison_basis,
        drivers=tuple(drivers),
    )
