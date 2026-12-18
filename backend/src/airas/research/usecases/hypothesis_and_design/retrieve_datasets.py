from airas.core.types.resources import DatasetSubfield
from airas.research.resources.datasets.registry import DATASETS_BY_SUBFIELD


def retrieve_datasets(dataset_subfield: DatasetSubfield):
    return DATASETS_BY_SUBFIELD.get(dataset_subfield, {})
