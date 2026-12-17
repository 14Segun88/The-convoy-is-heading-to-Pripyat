#pragma once

#include "CoreMinimal.h"
#include "GameFramework/GameModeBase.h"
#include "PripyatP6GameMode.generated.h"

class APripyatP6CombatManager;

UCLASS()
class BLOCKS_API APripyatP6GameMode : public AGameModeBase
{
	GENERATED_BODY()

public:
	APripyatP6GameMode();

	virtual void StartPlay() override;
};
