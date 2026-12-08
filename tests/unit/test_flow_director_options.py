"""Only single-direction flow routing is offered: Landlab's SPACE erosion
components and depression filler refuse MFD / D-infinity, so those options
crashed every run."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.data.models import Base, ComponentParam
from app.data.seed import (SUPPORTED_FLOW_DIRECTORS, backfill_component_metadata,
                           seed_database)


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    yield s
    s.close()


def flow_param(session):
    return session.query(ComponentParam).filter(ComponentParam.label == "flow_director").one()


def test_fresh_database_offers_only_single_direction_routing(session):
    seed_database(session)
    options = flow_param(session).validation.split("|")
    assert options == ["FlowDirectorSteepest", "FlowDirectorD8"]
    assert flow_param(session).default_value == "FlowDirectorD8"


def test_old_database_has_multi_direction_options_removed(session):
    seed_database(session)
    p = flow_param(session)
    p.validation = "FlowDirectorSteepest|FlowDirectorD8|FlowDirectorDINF|FlowDirectorMFD"
    p.default_value = "FlowDirectorSteepest"
    session.commit()
    assert backfill_component_metadata(session)
    p = flow_param(session)
    assert p.validation == SUPPORTED_FLOW_DIRECTORS
    assert p.default_value == "FlowDirectorD8"


def test_engine_refuses_multi_direction_routing():
    import numpy as np
    from landlab import RasterModelGrid
    from app.engine.components import FlowAccumulatorComponent
    grid = RasterModelGrid((5, 5))
    grid.add_field("topographic__elevation", np.arange(25.0), at="node")
    with pytest.raises(ValueError, match="several"):
        FlowAccumulatorComponent(grid, flow_director="FlowDirectorMFD")
