"""The simulation route: race strategies compared on one race's calibration (ADR 0017)."""

from fastapi import APIRouter

from f1_strategy.adapters.http.responses import INVALID, NOT_FOUND
from f1_strategy.adapters.http.services import Services
from f1_strategy.adapters.simulation_bodies import (
    SimulationRequest,
    SimulationResponse,
    strategy_response,
)

router = APIRouter(tags=["simulations"])


@router.post("/simulations", responses={**NOT_FOUND, **INVALID})
async def simulate_strategies(body: SimulationRequest, services: Services) -> SimulationResponse:
    """Nothing is stored: the strategies are simulated on the race's calibration on every
    request."""
    simulation = await services.simulate(body.session_key, body.driver_number, body.stints())
    return SimulationResponse(
        results=[strategy_response(result) for result in simulation.results],
        not_modelled=list(simulation.not_modelled),
    )
