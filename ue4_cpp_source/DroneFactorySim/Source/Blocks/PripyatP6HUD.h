#pragma once

#include "CoreMinimal.h"
#include "GameFramework/HUD.h"
#include "PripyatP6HUD.generated.h"

class UFont;

UCLASS()
class BLOCKS_API APripyatP6HUD : public AHUD
{
	GENERATED_BODY()

public:
	virtual void DrawHUD() override;

private:
	UPROPERTY()
	UFont* CachedFont = nullptr;

	void DrawPanelBox(float X, float Y, float W, float H, const FLinearColor& Bg, const FLinearColor& Border);
	void DrawCrispText(const FString& Txt, float X, float Y, int32 FontSize, const FLinearColor& Col, bool bCenterX = false);
	void DrawDiamond(float X, float Y, float R, const FLinearColor& Col, float Thickness = 2.f);
	void DrawWorldDiamondMarker(const FVector& WorldLoc, const FVector& CamLoc, const FRotator& CamRot, const FString& Label, const FLinearColor& Col, float Radius, float HpPct, bool bAllowEdgeArrow, bool bDoubleRing);
};
