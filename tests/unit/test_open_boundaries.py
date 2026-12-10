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


def test_pour_point_found_on_a_clipped_catchment_with_a_tied_outlet():
    """A clipped catchment (NoData all round, so the raster frame has no
    data) whose two lowest edge cells tie: Landlab refuses to pick, and the
    pour-point fallback must still find the outlet the valley drains to."""
    from app.engine.runner import _select_pour_point

    grid = RasterModelGrid((12, 12), xy_spacing=10.0)
    rows, cols = grid.node_y / 10.0, grid.node_x / 10.0
    # Steep valley sides draining to column 6, which slopes gently to row 2.
    z = 100.0 + 1.0 * rows + 10.0 * np.abs(cols - 6)
    nodata = (rows < 2) | (rows > 9) | (cols < 2) | (cols > 9)
    z[nodata] = -9999.0
    # A second cell on the far edge as low as the outlet, so they tie.
    outlet, decoy = grid.nodes[2, 6], grid.nodes[9, 2]
    z[decoy] = z[outlet]
    grid.add_field("topographic__elevation", z, at="node")

    assert _select_pour_point(grid, z) == outlet


def test_one_outlet_mode_puts_the_outlet_where_the_river_leaves(tmp_path):
    """The runner's catchment boundary: every edge closed except the pour
    point, even when a lower cell sits elsewhere on the edge."""
    from app.engine.runner import SimulationRunner

    grid = RasterModelGrid((12, 12), xy_spacing=10.0)
    rows, cols = grid.node_y / 10.0, grid.node_x / 10.0
    z = 100.0 + 1.0 * rows + 10.0 * np.abs(cols - 6)
    nodata = (rows < 2) | (rows > 9) | (cols < 2) | (cols > 9)
    z[nodata] = -9999.0
    outlet, lower = grid.nodes[2, 6], grid.nodes[9, 2]
    z[lower] = z[outlet] - 5.0  # lowest edge cell, but almost nothing drains to it
    grid.add_field("topographic__elevation", z, at="node")

    runner = SimulationRunner({"output_base_dir": str(tmp_path), "simulation_number": "t"})
    runner._set_catchment_boundary(grid, z)
    fixed = np.flatnonzero(grid.status_at_node == grid.BC_NODE_IS_FIXED_VALUE)
    assert list(fixed) == [outlet]
    assert grid.status_at_node[lower] == grid.BC_NODE_IS_CORE
