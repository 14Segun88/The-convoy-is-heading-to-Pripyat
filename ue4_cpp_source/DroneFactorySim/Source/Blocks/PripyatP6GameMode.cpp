#include "PripyatP6GameMode.h"
#include "PripyatP6CombatManager.h"
#include "PripyatP6HUD.h"
#include "PripyatSoldierPawn.h"

#include "Engine/World.h"
#include "GameFramework/PlayerController.h"
#include "Kismet/GameplayStatics.h"

APripyatP6GameMode::APripyatP6GameMode()
{
	DefaultPawnClass = APripyatSoldierPawn::StaticClass();
	HUDClass = APripyatP6HUD::StaticClass();
}

void APripyatP6GameMode::StartPlay()
{
	Super::StartPlay();

	UWorld* W = GetWorld();
	if (!W) return;

	FActorSpawnParameters Sp;
	Sp.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;
	APripyatP6CombatManager* Mgr = W->SpawnActor<APripyatP6CombatManager>(FVector::ZeroVector, FRotator::ZeroRotator, Sp);

	if (APripyatSoldierPawn* Soldier = Cast<APripyatSoldierPawn>(UGameplayStatics::GetPlayerPawn(W, 0)))
	{
		if (Mgr)
		{
			Mgr->RegisterPlayerPawn(Soldier);
			Soldier->SetCombatManager(Mgr);
		}
	}

	if (APlayerController* PC = UGameplayStatics::GetPlayerController(W, 0))
	{
		PC->bShowMouseCursor = false;
		PC->SetInputMode(FInputModeGameOnly());
	}
}
