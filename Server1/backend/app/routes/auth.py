from fastapi import APIRouter, Depends

from ..dependencies import get_current_user
from ..models import UserResponse


router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


@router.get("/me", response_model=UserResponse)
async def me(current_user=Depends(get_current_user)):
    return UserResponse(
        id=current_user.id,
        clerk_user_id=current_user.clerk_user_id,
        email=current_user.email,
        display_name=current_user.display_name,
    )
