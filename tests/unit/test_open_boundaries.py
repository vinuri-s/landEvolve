"""Open-edges mode lets water and sediment leave through every edge of the
area, for places with no single outlet such as a whole volcano."""
import numpy as np
from landlab import RasterModelGrid
from landlab.components import FlowAccumulator

from app.engine.runner import set_open_boundaries


def cone(n=21):
    grid = RasterModelGrid((n, n), xy_spacing=10.0)
    r = np.hypot(grid.x_of_node - grid.x_of_node.mean(), grid.y_of_node - grid.y_of_node.mean())
    grid.add_field("topographic__elevation", 1000.0 - r, at="node")
    return grid


def test_every_perimeter_cell_is_an_outlet_and_nodata_is_closed():
    grid = cone()
    nodata = np.zeros(grid.number_of_nodes, dtype=bool)
    nodata[grid.nodes[5, 5]] = True
    set_open_boundaries(grid, nodata)
    status = grid.status_at_node
    assert np.all(status[grid.perimeter_nodes] == grid.BC_NODE_IS_FIXED_VALUE)
    assert status[grid.nodes[5, 5]] == grid.BC_NODE_IS_CLOSED
    # Valid cells next to NoData become edge outlets too.
    assert status[grid.nodes[5, 6]] == grid.BC_NODE_IS_FIXED_VALUE
    assert status[grid.nodes[10, 10]] == grid.BC_NODE_IS_CORE


def test_a_cone_drains_off_every_side():
    grid = cone()
    set_open_boundaries(grid, np.zeros(grid.number_of_nodes, dtype=bool))
    FlowAccumulator(grid, flow_director="FlowDirectorD8").run_one_step()
    receivers = grid.at_node["flow__receiver_node"]
    sinks = np.unique(receivers[grid.core_nodes])
    # Flow from the cone reaches all four sides, not a single outlet.
    rows, cols = np.unravel_index(sinks[np.isin(sinks, grid.perimeter_nodes)], grid.shape)
    n = grid.shape[0] - 1
    assert {0, n} <= set(rows) and {0, n} <= set(cols)
